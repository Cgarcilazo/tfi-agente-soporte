from soporte_agent.config import Settings


def test_empty_values_from_env_example_mean_not_configured():
    settings = Settings(_env_file=None, planner="auto", gemini_api_key="", sysbrazo_bot_password="  ")
    assert settings.gemini_api_key is None and settings.sysbrazo_bot_password is None
    assert settings.resolved_planner() == "scripted"


def test_auto_uses_gemini_when_a_key_is_configured():
    assert Settings(_env_file=None, planner="auto", gemini_api_key="clave").resolved_planner() == "gemini"
