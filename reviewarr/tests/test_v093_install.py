"""0.9.3: the Unraid template installs without a master key file, and the workflow publishes both architectures."""
import os
import xml.etree.ElementTree as ET  # nosec B405 (our own files)

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(APP)


def _read(*parts):
    return open(os.path.join(REPO, *parts), encoding="utf-8").read()


def _fields():
    return {c.get("Target"): c for c in ET.fromstring(_read("reviewarr", "reviewarr.xml")).iter("Config")}


def test_the_master_key_file_is_optional_in_the_template():
    f = _fields()
    for target in ("/run/secrets/reviewarr_master_key", "REVIEWARR_MASTER_KEY_FILE"):
        c = f[target]   # Unraid uses Default when the value is empty: both must be empty, or the key file is wanted again
        assert c.get("Required") == "false" and not c.get("Default") and not (c.text or "").strip()
    assert "<Requires>" not in _read("reviewarr", "reviewarr.xml")


def test_only_the_port_and_the_data_folder_are_needed():
    assert {t for t, c in _fields().items() if c.get("Required") == "true"} == {"8099", "/data"}
    assert "TZ" not in _fields()   # Unraid passes its own


def test_the_template_keeps_the_protections_of_the_container():
    extra = ET.fromstring(_read("reviewarr", "reviewarr.xml")).findtext("ExtraParams")
    for flag in ("--read-only", "no-new-privileges", "--cap-drop=ALL", "--pids-limit", "noexec,nosuid"):
        assert flag in extra


def test_an_empty_key_file_variable_means_a_key_in_the_data_folder(monkeypatch):
    from reviewarr import secretbox
    monkeypatch.delenv("REVIEWARR_MASTER_KEY", raising=False)
    monkeypatch.setenv("REVIEWARR_MASTER_KEY_FILE", "")
    assert secretbox.master_source() == "data"


def test_the_profile_for_community_apps():
    r = ET.fromstring(_read("ca_profile.xml"))
    assert r.tag == "CommunityApplications" and (r.findtext("Profile") or "").strip()


def test_both_architectures_are_tried_before_they_are_published():
    w = _read(".github", "workflows", "build.yml")
    assert "platforms: linux/amd64,linux/arm64" in w
    assert w.index("try_install.sh reviewarr:try-amd64 reviewarr:try-arm64") < w.index("push: true")


def test_community_apps_offers_both_images():
    """Community Apps asks which image to install only when the template lists more than the default one."""
    root = ET.fromstring(_read("reviewarr", "reviewarr.xml"))
    assert root.findtext("Repository") == "ghcr.io/daniele-hk/reviewarr:latest"
    assert [b.findtext("Tag") for b in root.findall("Branch")] == ["latest", "develop"]
    assert all(b.findtext("TagDescription") for b in root.findall("Branch"))
