"""Tests for expert domain routing."""


def test_all_profiles_loaded():
    from app.expert.profiles import ALL_PROFILES
    assert len(ALL_PROFILES) == 14
    names = [p.name for p in ALL_PROFILES]
    assert "software_engineering" in names
    assert "cybersecurity" in names
    assert "robotics" in names


def test_detect_software():
    from app.expert.router import detect_domains
    domains = detect_domains("help me debug this code and fix the API")
    names = [d.name for d in domains]
    assert "software_engineering" in names


def test_detect_cybersecurity():
    from app.expert.router import detect_domains
    domains = detect_domains("audit the firewall and check for vulnerabilities")
    names = [d.name for d in domains]
    assert "cybersecurity" in names


def test_detect_nothing():
    from app.expert.router import detect_domains
    domains = detect_domains("what time is it")
    assert len(domains) == 0


def test_enhance_prompt():
    from app.expert.router import detect_domains, enhance_prompt
    domains = detect_domains("debug the server crash")
    base = "You are JARVIS."
    enhanced = enhance_prompt(domains, base)
    assert "You are JARVIS." in enhanced
    if domains:
        assert "Active expert domains" in enhanced


def test_domain_tools():
    from app.expert.profiles import ALL_PROFILES
    from app.expert.router import get_domain_tools
    tools = get_domain_tools(ALL_PROFILES[:2])
    assert isinstance(tools, list)
    assert len(tools) > 0
