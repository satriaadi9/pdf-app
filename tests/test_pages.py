from app.models import Setting
from tests.conftest import login


async def test_login_page_states_retention_and_domains(client, session) -> None:
    r = await client.get("/login")
    assert "Deleted after 1 hour." in r.text
    assert "@ciputra.ac.id or @student.ciputra.ac.id" in r.text
    session.add(Setting(key="retention_minutes", value=90))
    await session.commit()
    assert "Deleted after 90 minutes." in (await client.get("/login")).text


async def test_home_groups_every_tool_once(client, mock_google) -> None:
    from app.jobs.tools import GROUPS, TOOLS

    keys = [k for _, group in GROUPS for k in group]
    assert sorted(keys) == sorted(TOOLS)  # no tool missing from the home page, none twice
    await login(client, mock_google, "dosen@ciputra.ac.id")
    r = await client.get("/")
    for title, _ in GROUPS:
        assert f'<h2 class="group-title">{title}</h2>' in r.text
    assert r.text.count('class="card tool"') == len(TOOLS)


async def test_static_urls_are_content_versioned(client) -> None:
    import re

    html = (await client.get("/login")).text
    urls = re.findall(r'(?:src|href)="(/static/[^"]+)"', html)
    assert urls and all(re.search(r"\?v=[0-9a-f]{10}$", u) for u in urls)
    css = next(u for u in urls if "app.css" in u)
    r = await client.get(css)
    assert r.status_code == 200 and "page-login" in r.text
