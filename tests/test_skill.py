"""`web2mcp export-skill`: generate a SKILL.md so terminal agents can drive a profile via CLI."""

from test_v2 import ORIGIN, capture
from web2mcp.discover import discover
from web2mcp.skill import generate_skill
from web2mcp.storage import load_json, save_private


def test_discover_auto_writes_a_skill_md(tmp_path):
    save_private(tmp_path / "cap.json", capture())
    discover(tmp_path / "cap.json", tmp_path / "profile", [ORIGIN])
    skill = (tmp_path / "profile" / "SKILL.md").read_text(encoding="utf-8")
    assert "web2mcp call" in skill and "web2mcp list" in skill
    assert "--confirm" in skill  # the write safety flow is documented


def test_generate_skill_lists_reads_and_writes_distinctly(tmp_path):
    save_private(tmp_path / "cap.json", capture())
    # Default discover exposes GET reads plus the POST write (not read-only-safe here).
    discover(
        tmp_path / "cap.json",
        tmp_path / "profile",
        [ORIGIN],
        {
            "GET /api/me": {"name": "me", "read_only": True},
            "GET /api/records/{record_id}": {"name": "get_record", "read_only": True},
            "POST /api/records/{record_id}/decision": {"name": "decide", "read_only": False},
        },
    )
    result = generate_skill(tmp_path / "profile")
    assert result["reads"] >= 2 and result["writes"] >= 1
    text = (tmp_path / "profile" / "SKILL.md").read_text(encoding="utf-8")
    assert "`me` (read)" in text
    assert "`decide` (write)" in text
    # The write tool shows both a preview and a --confirm invocation.
    decide_section = text.split("`decide` (write)")[1]
    assert "# preview" in decide_section and "--confirm" in decide_section


def test_generate_skill_handles_profile_with_no_published_tools(tmp_path):
    save_private(tmp_path / "cap.json", capture())
    # read-only-safe hides the writes; reads are still published, so make an all-internal case:
    discover(tmp_path / "cap.json", tmp_path / "profile", [ORIGIN], read_only_safe=True)
    manifest = load_json(tmp_path / "profile" / "manifest.json")
    for op in manifest["operations"]:
        op["internal"] = True
    save_private(tmp_path / "profile" / "manifest.json", manifest)
    result = generate_skill(tmp_path / "profile")
    assert result["tools"] == 0
    text = (tmp_path / "profile" / "SKILL.md").read_text(encoding="utf-8")
    assert "No published tools yet" in text
