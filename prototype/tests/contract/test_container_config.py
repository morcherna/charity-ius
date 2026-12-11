from pathlib import Path

import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_default_container_is_locked_down_and_resource_limited() -> None:
    compose = yaml.safe_load(
        (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )
    service = compose["services"]["prototype"]
    assert service["network_mode"] == "none"
    assert service["read_only"] is True
    assert "10001:10001" == service["user"]
    assert "no-new-privileges:true" in service["security_opt"]
    assert service["mem_limit"] == "512m"
    assert float(service["cpus"]) == 1.0
    assert any("noexec" in item for item in service["tmpfs"])
    assert any("/app/data/runtime" in item for item in service["volumes"])
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER 10001:10001" in dockerfile
    assert "chown -R 10001:10001 /app/data/runtime" in dockerfile


def test_anthropic_override_requires_explicit_network_configuration() -> None:
    base = yaml.safe_load(
        (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )
    override = yaml.safe_load(
        (PROJECT_ROOT / "docker-compose.anthropic.yml").read_text(encoding="utf-8")
    )
    service = override["services"]["prototype"]
    assert service["network_mode"] == "bridge"
    assert service["environment"]["MATCHING_AGENT_MODEL"] == "anthropic"
    assert service["environment"]["ANTHROPIC_API_KEY"].startswith(
        "${ANTHROPIC_API_KEY:?"
    )
    assert service["build"]["args"]["INSTALL_ANTHROPIC"] == "1"
    assert base["services"]["prototype"]["network_mode"] == "none"
