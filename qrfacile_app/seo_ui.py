import os
import re

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse, Response


from qrfacile_app.public_guides import GUIDES, MODULES, ORIGIN, PAGES, guide, path

router = APIRouter(tags=["seo"])

PUBLIC_BASE_URL = ORIGIN
for route in PAGES:
    router.add_api_route(route, guide, methods=["GET"], include_in_schema=False)

# Publish a site verification file only when the operator explicitly configures it.
INDEXNOW_KEY = os.getenv("QRFACILE_INDEXNOW_KEY", "")
if re.fullmatch(r"[a-zA-Z0-9-]{8,128}", INDEXNOW_KEY):
    @router.get(f"/{INDEXNOW_KEY}.txt", include_in_schema=False)
    def indexnow_file():
        return PlainTextResponse(INDEXNOW_KEY)


EXAMPLES = tuple(f"/static/scopri/{name}.html" for name in ("index", *MODULES))

PUBLIC_PAGES = (
    ("/", "1.0"),
    ("/wine", "0.9"),
    ("/pricing", "0.9"),
    ("/legal", "0.4"),
    ("/privacy", "0.4"),
    ("/cookies", "0.3"),
    ("/terms", "0.4"),
    ("/trust", "0.6"),
    ("/support", "0.6"),
    ("/ai-policy", "0.5"),
) + tuple((url, "0.8") for url in (*EXAMPLES, *PAGES))

PRIVATE_PATHS = (
    "/admin/",
    "/api/",
    "/app/",
    "/e/",
    "/internal/",
    "/paypal/",
    "/preview/",
    "/studio/",
    "/uploads/",
    "/verify-email/",
)


def _robots_group(user_agent: str) -> str:
    lines = [f"User-agent: {user_agent}", "Allow: /"]
    lines.extend(f"Disallow: {path}" for path in PRIVATE_PATHS)
    return "\n".join(lines)


@router.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
def robots_txt():
    groups = [
        _robots_group("*"),
        _robots_group("OAI-SearchBot"),
        _robots_group("GPTBot"),
    ]
    return PlainTextResponse(
        "\n\n".join(groups)
        + f"\n\nSitemap: {PUBLIC_BASE_URL}/sitemap.xml\n",
        media_type="text/plain; charset=utf-8",
    )


@router.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml():
    urls = "\n".join(
        "  <url>"
        f"<loc>{PUBLIC_BASE_URL}{path}</loc>"
        f"<priority>{priority}</priority>"
        "</url>"
        for path, priority in PUBLIC_PAGES
    )
    payload = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n"
        "</urlset>\n"
    )
    return Response(payload, media_type="application/xml; charset=utf-8")


@router.get("/llms.txt", response_class=PlainTextResponse, include_in_schema=False)
def llms_txt():
    modules = "\n".join(
        f"- {key}: {item['title']} — {item['summary']} {ORIGIN}{path('en', key)}"
        for key, item in GUIDES["en"]["modules"].items()
    )
    languages = "\n".join(
        f"- {data['language']}: {ORIGIN}{path(lang)}" for lang, data in GUIDES.items()
    )
    return PlainTextResponse(f"""# QRFACILE

QRFacile is a B2B dynamic QR service operated by Enolab S.r.l. in Italy.
Examples describe use cases, not guaranteed availability in every country.
For purchases outside Italy request a quote. Guide languages do not imply dashboard languages.

## Modules
{modules}

## Guides
{languages}

## Official sources
- Wine: {ORIGIN}/wine
- Current plans and prices: {ORIGIN}/pricing
- Support and international quotes: {ORIGIN}/support
- Legal: {ORIGIN}/legal
- Privacy: {ORIGIN}/privacy
- AI policy: {ORIGIN}/ai-policy

## Important limitations
- QRFACILE is a technical support tool and does not replace legal or regulatory advice.
- Compliance suggestions and AI-assisted functions require human review before publication.
- Public mandatory e-label pages are separated from sales and marketing content and do not track visitors.
""")
