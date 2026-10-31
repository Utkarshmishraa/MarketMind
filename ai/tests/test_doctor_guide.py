from aiad.core.doctor_guide import (
    cli_surface,
    doctor_guide_prompt,
    validate_doctor_guide,
)

GOOD = """# Using ai-router doctor

## What doctor checks
`ai-router doctor` is read-only. It reports hardware, Ollama and installed models.

## Reading the output
Exit code 1 means Ollama is not reachable; exit code 0 means it is. Use `ai-router doctor --endpoint http://127.0.0.1:11434`.

## Troubleshooting
- Ollama is not reachable: start Ollama yourself; there is no cloud fallback.
- No Qwen model installed: install one yourself; doctor never downloads models.
- Cloud models are excluded from LOCAL_ONLY.
- A non-loopback endpoint is not verified local.
- Low free VRAM: a resident model may belong to another app.
"""
S = cli_surface()


def test_cli_surface_is_the_real_cli():
    assert {"doctor", "health", "local", "evidence", "trial"} <= set(S)
    assert "--endpoint" in S["doctor"]


def test_good_guide_passes():
    assert validate_doctor_guide(GOOD, S) == []
    assert validate_doctor_guide("```markdown\n" + GOOD + "```", S) == []


def test_invented_command_and_flag_rejected():
    errs = validate_doctor_guide(GOOD + "\nRun `ai-router fix --all`.", S)
    assert any("unknown command 'ai-router fix'" in e for e in errs)
    errs = validate_doctor_guide(GOOD + "\nRun `ai-router doctor --fix`.", S)
    assert any("no option --fix" in e for e in errs)


def test_missing_sections_and_topics_rejected():
    errs = " | ".join(validate_doctor_guide("# T\n\ntext about doctor", S))
    for needle in ("what doctor checks", "does not cover: low free vram", "does not cover: read-only"):
        assert needle in errs


def test_false_capability_claim_rejected_but_negated_form_allowed():
    bad = GOOD + "\nDoctor will automatically pull a Qwen model if missing.\n"
    assert any("unsupported claim" in e for e in validate_doctor_guide(bad, S))
    assert validate_doctor_guide(GOOD + "\nDoctor never pulls models.\n", S) == []


def test_prompt_contains_only_real_option():
    p = doctor_guide_prompt()
    assert "--endpoint" in p and "read-only" in p


def test_exit_code_phrasing_variants():
    from aiad.core.doctor_guide import _EXIT_ONE

    for ok in ("The exit code is 0 if reachable, and 1 if it is not.", "exits with 1", "returns 0 or 1."):
        assert _EXIT_ONE.search(ok), ok
    for bad in ("exit code 10 is wrong", "version 1.5", "no exit information"):
        assert not _EXIT_ONE.search(bad), bad
