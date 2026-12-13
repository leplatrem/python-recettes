import hashlib
import html
import re
from importlib import resources
from pathlib import Path

import pytest
from PIL import Image

from recettes import __version__
from recettes.utils import RecettesError
from recettes.website import BuildOptions, build, lint


@pytest.mark.parametrize(
    ("theme", "source_theme"),
    [(None, "default"), ("minimalist", "minimalist")],
    ids=["default-by-default", "minimalist-selected"],
)
def test_build_copies_selected_theme_as_style_css(
    tmp_path: Path, write_recipe_files, theme: str | None, source_theme: str
) -> None:
    source = write_recipe_files({"simple.md": "A simple recipe.\n"})
    output = tmp_path / "site"
    options = BuildOptions(theme=theme) if theme else None

    build(source, output, options)

    static = resources.files("recettes") / "static"
    expected = (
        (static / "base.css").read_bytes()
        + b"\n"
        + (static / f"{source_theme}.css").read_bytes()
    )
    assert (output / "assets" / "style.css").read_bytes() == expected
    assert not (output / "assets" / "default.css").exists()
    assert not (output / "assets" / "minimalist.css").exists()


def test_build_rejects_unknown_theme(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({"simple.md": "A simple recipe.\n"})

    with pytest.raises(RecettesError, match="Unknown theme"):
        build(source, tmp_path / "site", BuildOptions(theme="unknown"))


def test_simple_mode_volumes_and_unknown_density_warning(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    write_recipe_files,
) -> None:
    source = write_recipe_files({
        "cake.md": (
            "Mix {{ 110g of flour }}, {{ 1 tbsp of oil }}, {{ 3 eggs }} "
            "and {{ 50g of ginger }}.\n"
        )
    })
    output = tmp_path / "site"

    build(source, output)

    recipe = (output / "recipes" / "cake.html").read_text(encoding="utf-8")
    assert '<label class="simple-toggle" title="🥛 = 200 ml, 🥄 = 15 ml">' in recipe
    assert 'data-name="of flour" data-ml="200.0">' in recipe
    assert 'data-name="of oil" data-ml="15.0">' in recipe
    assert 'data-name="eggs">' in recipe
    assert 'data-name="of ginger">' in recipe
    assert "'cake.md': unknown density for 'of ginger'" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("filename", "recipe", "options"),
    [
        ("eggs", "Boil {{ 2 eggs }}.\n", BuildOptions()),
        (
            "cake",
            "Mix {{ 110g of flour }} and {{ 50g of ginger }}.\n",
            BuildOptions(simple_mode=False),
        ),
    ],
    ids=["no-measurable-ingredients", "simple-mode-disabled"],
)
def test_simple_toggle_hidden_without_simple_quantities(
    tmp_path: Path,
    write_recipe_files,
    capsys: pytest.CaptureFixture[str],
    filename: str,
    recipe: str,
    options: BuildOptions,
) -> None:
    source = write_recipe_files({f"{filename}.md": recipe})
    output = tmp_path / "site"

    build(source, output, options)

    page = (output / "recipes" / f"{filename}.html").read_text(encoding="utf-8")
    assert '<label class="simple-toggle" title="🥛 = 200 ml, 🥄 = 15 ml" hidden>' in page
    if not options.simple_mode:
        assert "data-ml" not in page
        assert "unknown density" not in capsys.readouterr().err


def test_build_recipe_site_with_frontmatter_images_and_portion_controls(
    tmp_path: Path, write_recipe_files
) -> None:
    source = write_recipe_files({
        "soupe-oignon.md": (
            "---\ntitle: Soupe à l'oignon\nportions: 4\npreparation: 45\n"
            "cuisson: 15\ntags: hiver, soupe\nlang: fr\nauteur: Test\n---\n\n"
            "# Préparation\n\nMélangez {{ 4 oignons }} et {{ 50g de beurre }}.\n\n"
            "Ajoutez {{ 20 g de beurre }} et {{ 1/2 cac de sel }}.\n"
            "Goûtez, puis ajoutez {{ 0.5cac de sel }} si besoin.\n"
        ),
        "soupe-oignon-1.jpg": b"fake jpeg",
    })
    output = tmp_path / "site"

    assert build(source, output) == 1

    index = (output / "index.html").read_text(encoding="utf-8")
    recipe = (output / "recipes" / "soupe-oignon.html").read_text(encoding="utf-8")
    assert not (output / "data").exists()
    assert not (output / "recipes.json").exists()
    assert '<a href="recipes/soupe-oignon.html"><div class="card-body">' in index
    assert '<p class="card-excerpt">Mélangez 4 oignons et 50g de beurre.</p>' in index
    assert '<span class="tag">hiver</span>' in index
    assert 'data-tag="hiver" style="--tag-weight: 1">' in index
    assert 'placeholder="Rechercher parmi 1 recettes"' in index
    assert 'rel="prefetch"' not in index
    assert '<script type="speculationrules">' in index
    assert '<h2 class="ingredients-title">Ingrédients</h2>' in recipe
    assert '<html lang="fr">' in recipe
    assert "<title>Soupe à l&#39;oignon</title>" in recipe
    assert '<a class="tag" href="../index.html?tag=hiver">hiver</a>' in recipe
    properties = [("preparation", "45"), ("cuisson", "15"), ("lang", "fr"), ("auteur", "Test")]
    for name, value in properties:
        assert f"<dt>{name}</dt><dd>{value}</dd>" in recipe
    assert '<div class="servings" id="servings-control" data-portions="4">' in recipe
    assert '<strong id="servings-count">4</strong>' in recipe
    assert (
        '<ul class="ingredient-list">'
        '<li data-ingredient data-amount="4.0" data-unit="" data-name="oignons">4 oignons</li>'
        '<li data-ingredient data-amount="70.0" data-unit="g" data-name="de beurre" '
        'data-ml="76.92">70 g de beurre</li>'
        '<li data-ingredient data-amount="1.0" data-unit="c. à c." data-name="de sel" '
        'data-ml="5.0">1 c. à c. de sel</li>'
        "</ul>"
    ) in recipe
    assert (
        'Ajoutez <span data-ingredient data-amount="20.0" data-unit="g" '
        'data-name="de beurre" data-ml="21.98">20 g de beurre</span>'
    ) in recipe
    assert "RECIPEINGREDIENTTOKEN" not in recipe
    search = html.unescape(re.search(r'data-search="([^"]*)"', index).group(1))
    assert "4 oignons" in search
    assert "auteur Test" in search
    assert "<" not in search
    assert "TOKEN" not in search
    assert '<article class="recipe-card" lang="fr"' in index
    assert (
        '<img src="../assets/images/soupe-oignon-1.jpg" '
        'alt="Soupe à l&#39;oignon, photo 1" loading="lazy">'
    ) in recipe
    assert (output / "assets" / "images" / "soupe-oignon-1.jpg").read_bytes() == b"fake jpeg"


def test_recipe_without_portions_has_no_toggle_and_properties_are_optional(
    tmp_path: Path, write_recipe_files
) -> None:
    source = write_recipe_files(
        {"simple.md": "---\ntitle: Simple\ntags: quick\n---\n\nJust a recipe.\n"}
    )
    output = tmp_path / "site"

    build(source, output)

    recipe = (output / "recipes" / "simple.html").read_text(encoding="utf-8")
    assert '<div class="servings" id="servings-control" hidden>' in recipe
    assert '<dl class="recipe-properties" id="recipe-properties" hidden></dl>' in recipe
    assert '<ul class="ingredient-list"></ul>' in recipe
    assert "<p>Just a recipe.</p>" in recipe


def test_asset_urls_are_versioned_with_content_hash(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({"simple.md": "Just a recipe.\n"})
    output = tmp_path / "site"

    build(source, output)

    def version(filename: str) -> str:
        content = (output / "assets" / filename).read_bytes()
        return hashlib.sha256(content).hexdigest()[:10]

    index = (output / "index.html").read_text(encoding="utf-8")
    recipe = (output / "recipes" / "simple.html").read_text(encoding="utf-8")
    assert f'href="assets/style.css?v={version("style.css")}"' in index
    assert f'src="assets/app.js?v={version("app.js")}"' in index
    assert f'href="../assets/style.css?v={version("style.css")}"' in recipe
    assert f'src="../assets/recipe.js?v={version("recipe.js")}"' in recipe
    assert f'href="../assets/favicon.svg?v={version("favicon.svg")}"' in recipe
    assert not re.search(r"\{\{ \w+ \}\}", index + recipe)


def test_images_are_placed_as_main_picture_in_sections_or_gallery(
    tmp_path: Path, write_recipe_files
) -> None:
    source = write_recipe_files(
        {
            "tarte.md": (
                "---\ntitle: Tarte\n---\n\n# Préparation\n\n## Étape 1\n\nÉtalez la pâte.\n\n"
                "## Étape 2\n\nAjoutez {{ 3 pommes }}.\n"
            ),
            "tarte-citron.md": "Une autre tarte.\n",
            "tarte.jpg": b"fake",
            "tarte-etape-1.png": b"fake",
            "tarte-inconnu.webp": b"fake",
            "tarte-citron.jpg": b"fake",
        }
    )
    output = tmp_path / "site"

    build(source, output)

    recipe = (output / "recipes" / "tarte.html").read_text(encoding="utf-8")
    main = '<figure class="recipe-main-image"><img src="../assets/images/tarte.jpg" alt="Tarte">'
    assert main in recipe
    assert recipe.index("ingredient-list") < recipe.index(main) < recipe.index("recipe-content")
    step = (
        '<p>Étalez la pâte.</p>\n<div class="recipe-step-images"><figure>'
        '<img src="../assets/images/tarte-etape-1.png" alt="Tarte – Étape 1" loading="lazy">'
        "</figure></div>\n"
        "<h2>Étape 2</h2>"
    )
    assert step in recipe
    gallery = recipe[recipe.index('id="recipe-gallery"') :]
    assert "tarte-inconnu.webp" in gallery
    assert 'alt="Tarte – inconnu"' in gallery
    assert "tarte-citron.jpg" not in recipe
    index = (output / "index.html").read_text(encoding="utf-8")
    assert '<img class="card-image" src="assets/images/thumbnails/tarte.jpg"' in index
    other = (output / "recipes" / "tarte-citron.html").read_text(encoding="utf-8")
    assert 'src="../assets/images/tarte-citron.jpg"' in other


def test_edit_link_only_when_edit_url_given(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({"soupe oignon.md": "Hello"})

    build(source, tmp_path / "plain")
    plain = (tmp_path / "plain" / "recipes" / "soupe oignon.html").read_text(encoding="utf-8")
    assert "{{ edit_link }}" not in plain
    assert 'aria-label="Edit' not in plain

    build(
        source,
        tmp_path / "edit",
        BuildOptions(edit_url="https://codeberg.org/me/recipes/_edit/main/r/"),
    )
    page = (tmp_path / "edit" / "recipes" / "soupe oignon.html").read_text(encoding="utf-8")
    assert (
        '<a href="https://codeberg.org/me/recipes/_edit/main/r/soupe%20oignon.md" '
        'aria-label="Edit (opens in a new tab)" title="Edit (opens in a new tab)" '
        'target="_blank" rel="noopener">✎</a>'
    ) in page


def test_open_graph_image_uses_small_picture(tmp_path: Path, write_recipe_files) -> None:
    # Messaging apps (WhatsApp...) ignore heavy pictures: share the small version.
    source = write_recipe_files({"tarte-aux-pommes.md": "# Tarte\n"})
    Image.new("RGB", (400, 300), "red").save(source / "tarte-aux-pommes.jpg")
    output = tmp_path / "site"

    build(source, output, BuildOptions(base_url="https://example.com/", image_width=200))

    recipe = (output / "recipes" / "tarte-aux-pommes.html").read_text(encoding="utf-8")
    assert (
        '<meta property="og:image" '
        'content="https://example.com/assets/images/small/tarte-aux-pommes.jpg">'
    ) in recipe
    assert '<meta property="og:image:width" content="100">' in recipe
    assert '<meta property="og:image:height" content="75">' in recipe


def test_open_graph_tags(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({
        "tarte.md": '---\ntitle: Tarte "citron"\ntags: dessert, été\n---\n\nUne tarte acidulée.\n',
        "tarte.jpg": b"fake jpeg",
    })
    output = tmp_path / "site"

    build(
        source, output, BuildOptions(title="Mes recettes", base_url="https://example.com/recettes")
    )

    recipe = (output / "recipes" / "tarte.html").read_text(encoding="utf-8")
    assert '<meta property="og:title" content="Tarte &#34;citron&#34;">' in recipe
    assert '<meta property="og:type" content="article">' in recipe
    assert '<meta property="og:site_name" content="Mes recettes">' in recipe
    assert '<meta property="og:description" content="Une tarte acidulée.">' in recipe
    assert '<meta name="description" content="Une tarte acidulée.">' in recipe
    assert (
        '<meta property="og:url" content="https://example.com/recettes/recipes/tarte.html">'
        in recipe
    )
    assert (
        '<meta property="og:image" content="https://example.com/recettes/assets/images/tarte.jpg">'
        in recipe
    )
    assert '<meta property="article:tag" content="dessert">' in recipe
    assert '<meta property="article:tag" content="été">' in recipe
    assert '<meta property="og:locale" content="en">' in recipe
    assert '<meta name="twitter:card" content="summary_large_image">' in recipe
    assert '<link rel="canonical" href="https://example.com/recettes/recipes/tarte.html">' in recipe
    index = (output / "index.html").read_text(encoding="utf-8")
    assert '<meta property="og:type" content="website">' in index
    assert '<meta property="og:url" content="https://example.com/recettes/">' in index
    assert '<meta name="description" content="1 recipe">' in index
    assert '<meta name="twitter:card" content="summary">' in index
    assert (output / "sitemap.xml").read_text(encoding="utf-8") == (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        "  <url><loc>https://example.com/recettes/</loc></url>\n"
        "  <url><loc>https://example.com/recettes/recipes/tarte.html</loc></url>\n"
        "</urlset>\n"
    )

    build(source, output, BuildOptions(description="Family recipes", lang="fr-CA"))
    index = (output / "index.html").read_text(encoding="utf-8")
    assert '<meta name="description" content="Family recipes">' in index


def test_open_graph_tags_without_base_url(
    tmp_path: Path, no_ci_env, write_recipe_files
) -> None:
    source = write_recipe_files({"tarte.md": "Une tarte.\n", "tarte.jpg": b"fake jpeg"})
    output = tmp_path / "site"

    build(source, output)

    recipe = (output / "recipes" / "tarte.html").read_text(encoding="utf-8")
    assert '<meta name="description" content="Une tarte.">' in recipe
    assert "og:" not in recipe
    assert "og:" not in (output / "index.html").read_text(encoding="utf-8")
    assert "canonical" not in recipe
    assert not (output / "sitemap.xml").exists()


def test_license_shown_in_footer(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({"eggs.md": "Boil {{ 2 eggs }}.\n"})

    build(source, tmp_path / "default")
    for page in ("index.html", "recipes/eggs.html"):
        html = (tmp_path / "default" / page).read_text(encoding="utf-8")
        assert (
            '<a href="https://creativecommons.org/licenses/by/4.0/">Copyrights CC-BY</a> —'
            " Built with"
        ) in html

    build(source, tmp_path / "custom", BuildOptions(license="© *Me*"))
    html = (tmp_path / "custom" / "index.html").read_text(encoding="utf-8")
    assert "© <em>Me</em> — Built with" in html

    build(source, tmp_path / "none", BuildOptions(license=""))
    html = (tmp_path / "none" / "index.html").read_text(encoding="utf-8")
    assert "—" not in html.split('class="site-footer"')[1]


def test_build_removes_outputs_of_deleted_recipes(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files(
        {"soup.md": "Hot.", "cake.md": "Sweet.", "cake.jpg": b"fake jpeg"}
    )
    output = tmp_path / "site"
    build(source, output)
    (output / "CNAME").write_text("recipes.example.com", encoding="utf-8")

    (source / "cake.md").unlink()
    (source / "cake.jpg").unlink()
    build(source, output)

    assert (output / "recipes" / "soup.html").exists()
    assert not (output / "recipes" / "cake.html").exists()
    assert not (output / "assets" / "images" / "cake.jpg").exists()
    assert (output / "CNAME").exists()


def test_lint_checks_links_and_densities(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], write_recipe_files
) -> None:
    source = write_recipe_files({"cake.md": "Add {{ 50g of ginger }}.\n"})

    assert lint(source) == 1
    assert "unknown density for 'of ginger'" in capsys.readouterr().err
    assert not (tmp_path / "site").exists()

    (source / "soup.md").write_text("Serve with [bread](bread.md).\n", encoding="utf-8")
    with pytest.raises(RecettesError, match=r"links to missing file 'bread\.md'"):
        lint(source)


def test_interface_language(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files(
        {"soup.md": "Hot.", "sopa.md": "---\nlang: es\n---\nCaliente."}
    )

    build(source, tmp_path / "default")
    index = (tmp_path / "default" / "index.html").read_text(encoding="utf-8")
    soup = (tmp_path / "default" / "recipes" / "soup.html").read_text(encoding="utf-8")
    sopa = (tmp_path / "default" / "recipes" / "sopa.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in index
    assert 'placeholder="Search 2 recipes"' in index
    assert ">Ingredients</h2>" in soup
    assert '<html lang="es">' in sopa
    assert ">Ingredientes</h2>" in sopa
    assert (
        'Hecho con <a href="https://github.com/leplatrem/python-recettes">'
        f"Recettes v{__version__}</a>"
    ) in sopa

    build(source, tmp_path / "french", BuildOptions(lang="fr-CA"))
    index = (tmp_path / "french" / "index.html").read_text(encoding="utf-8")
    soup = (tmp_path / "french" / "recipes" / "soup.html").read_text(encoding="utf-8")
    assert '<html lang="fr-CA">' in index
    assert 'aria-label="Filtrer par étiquette"' in index
    assert 'aria-label="Retour"' in soup


def test_build_reports_progress_of_pictures(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({
        "soup.md": "Hot.",
        "soup.jpg": b"fake jpeg",
        "soup-1.jpg": b"fake jpeg",
        "cake.md": "Sweet.",
    })
    calls = []

    build(source, tmp_path / "site", progress=lambda *args: calls.append(args))

    assert calls == [(1, 2, "soup-1.jpg"), (2, 2, "soup.jpg")]


def build_one(tmp_path: Path, markdown: str, diagrams: bool = True) -> str:
    source = tmp_path / "recipes"
    source.mkdir(exist_ok=True)
    (source / "recipe.md").write_text(markdown, encoding="utf-8")
    build(source, tmp_path / "site", BuildOptions(diagrams=diagrams))
    page = (tmp_path / "site" / "recipes" / "recipe.html").read_text(encoding="utf-8")
    match = re.search(r'<div class="recipe-schema">(.*)</div>\n', page)
    # The summary title is only shown with a diagram.
    assert bool(match) == ('<h2 class="summary-title">' in page)
    return match.group(1) if match else ""


def test_diagram_nests_each_step_around_the_one_before(tmp_path: Path) -> None:
    diagram = build_one(
        tmp_path,
        "From grandma.\n\n# Preparation\n\n"
        "1. **Cream** {{ 100g butter }} with {{ 200g of sugar }}.\n"
        "2. *Beat in* {{ 2 eggs }}.\n"
        "3. **Bake** for *30min*.\n",
    )

    texts = re.findall(r">([^<]+)<", diagram)
    assert texts == [
        "100 g butter",
        "200 g of sugar",
        "Cream",
        "2 eggs",
        "Beat in",
        "Bake 30min",
    ]
    assert diagram.startswith('<div class="schema-step"><div class="schema-inputs">' * 3)
    assert 'data-amount="100.0" data-unit="g" data-name="butter"' in diagram


def test_diagram_stops_at_the_section_after_the_steps(tmp_path: Path) -> None:
    diagram = build_one(
        tmp_path,
        "# Preparation\n\n"
        "## Step 1\n\n**Mix** {{ 100g flour }}.\n\n"
        "## Step 2\n\n**Bake**.\n\n"
        "# Notes\n\nTry it with {{ 50g of raspberries }}.\n\n- Less sugar\n",
    )

    texts = re.findall(r">([^<]+)<", diagram)
    assert texts == ["100 g flour", "Mix", "Bake"]


def test_diagram_labels_are_escaped(tmp_path: Path) -> None:
    diagram = build_one(tmp_path, "**Mix <b> &** {{ 100g flour }}.\n")

    assert '<div class="schema-label">Mix &lt;b&gt; &amp;</div>' in diagram


def test_diagram_leaves_out_paragraphs_without_emphasis_nor_ingredients(tmp_path: Path) -> None:
    diagram = build_one(
        tmp_path,
        "Mix {{ 100g flour }} *and* {{ 1 egg }}.\n\n"
        "Let it rest.\n\n"
        "**Bake** in a ***hot** oven*, `220ºC`.\n",
    )

    texts = re.findall(r">([^<]+)<", diagram)
    assert texts == ["100 g flour", "1 egg", "and", "Bake hot oven"]


def test_ingredients_without_emphasis_go_to_the_next_step(tmp_path: Path) -> None:
    diagram = build_one(
        tmp_path,
        "**Beat** {{ 3 eggs }}.\n\n"
        "Add {{ feta }} and {{ olives }}.\n\n"
        "**Bake**.\n\n"
        "Serve with {{ salad }}.\n",
    )

    texts = re.findall(r">([^<]+)<", diagram)
    assert texts == ["3 eggs", "Beat", "feta", "olives", "salad", "Bake"]
    assert diagram.count('<div class="schema-step">') == 2


@pytest.mark.parametrize(
    "markdown",
    [
        "Mix {{ 100g flour }}.\n\nBake with {{ 1 egg }}.\n",
        "1. Mix flour and water.\n2. Bake.\n",
    ],
    ids=["no-emphasis", "no-ingredient-markers"],
)
def test_recipe_without_diagram_inputs_has_no_diagram(tmp_path: Path, markdown: str) -> None:
    assert build_one(tmp_path, markdown) == ""


def test_diagrams_follow_the_option_unless_the_recipe_says_otherwise(tmp_path: Path) -> None:
    step = "**Mix** {{ 100g flour }}.\n"

    assert build_one(tmp_path, step, diagrams=False) == ""
    assert build_one(tmp_path, "---\ndiagram: true\n---\n" + step, diagrams=False) != ""
    assert build_one(tmp_path, "---\ndiagram: false\n---\n" + step) == ""
    assert "diagram</dt>" not in (tmp_path / "site/recipes/recipe.html").read_text("utf-8")


def test_recipe_pages_beside_the_home_page(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({
        "tarte.md": "---\ntags: dessert\n---\n\n# Étape 1\n\nAvec du [caramel](caramel.md).\n",
        "caramel.md": "Du caramel.\n",
        "tarte.jpg": b"fake jpeg",
        "tarte-etape-1.jpg": b"fake jpeg",
    })
    output = tmp_path / "site"
    output.mkdir()
    (output / "404.html").write_text("Not found", encoding="utf-8")
    (output / "old.html").write_text('<meta name="generator" content="Recettes">\n')
    options = BuildOptions(recipes_folder="", base_url="https://example.com/")

    build(source, output, options)

    assert not (output / "recipes").exists()
    assert not (output / "old.html").exists()
    assert (output / "404.html").read_text(encoding="utf-8") == "Not found"
    index = (output / "index.html").read_text(encoding="utf-8")
    assert '<a href="tarte.html"><div class="card-body">' in index
    assert '"href_matches": "*.html"' in index
    recipe = (output / "tarte.html").read_text(encoding="utf-8")
    assert 'href="assets/style.css?v=' in recipe
    assert 'src="assets/recipe.js?v=' in recipe
    assert '<a href="index.html" aria-label="Back">' in recipe
    assert '<a class="tag" href="index.html?tag=dessert">' in recipe
    assert '<img src="assets/images/tarte.jpg"' in recipe
    assert '<img src="assets/images/tarte-etape-1.jpg"' in recipe
    assert 'href="caramel.html"' in recipe
    assert '<link rel="canonical" href="https://example.com/tarte.html">' in recipe
    sitemap = (output / "sitemap.xml").read_text(encoding="utf-8")
    assert "<loc>https://example.com/tarte.html</loc>" in sitemap

    # Removed recipes are not published anymore.
    (source / "caramel.md").unlink()
    (source / "tarte.md").write_text("Tarte.\n", encoding="utf-8")
    build(source, output, options)
    assert not (output / "caramel.html").exists()


def test_nested_recipes_folder(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({"tarte.md": "Tarte.\n"})
    output = tmp_path / "site"

    build(source, output, BuildOptions(recipes_folder="/fr/recettes/"))

    index = (output / "index.html").read_text(encoding="utf-8")
    assert '<a href="fr/recettes/tarte.html">' in index
    recipe = (output / "fr" / "recettes" / "tarte.html").read_text(encoding="utf-8")
    assert '<a href="../../index.html" aria-label="Back">' in recipe


@pytest.mark.parametrize("folder", ["..", "a/../..", "assets", "assets/x"])
def test_invalid_recipes_folder(tmp_path: Path, write_recipe_files, folder: str) -> None:
    source = write_recipe_files({"tarte.md": "Tarte.\n"})

    with pytest.raises(RecettesError, match="Invalid recipes folder"):
        build(source, tmp_path / "site", BuildOptions(recipes_folder=folder))


def test_recipe_named_index_beside_the_home_page(tmp_path: Path, write_recipe_files) -> None:
    source = write_recipe_files({"index.md": "Index.\n"})

    with pytest.raises(RecettesError, match="would replace the home page"):
        build(source, tmp_path / "site", BuildOptions(recipes_folder=""))
    build(source, tmp_path / "site")
