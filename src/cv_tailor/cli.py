"""CLI entry point for cv-tailor."""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import click
from dotenv import load_dotenv


def _run_eval_suite_after_run() -> None:
    """Run the deterministic eval suite and print a one-line summary.

    Called automatically after every successful `run` and `continue` command.
    Failures are printed as warnings but never abort the CLI — the CV is already
    written and the eval result is informational.
    """
    import importlib.util

    evals_dir = (Path(__file__).parents[2] / "evals").resolve()
    eval_run_path = evals_dir / "run.py"
    if not eval_run_path.exists():
        return  # eval suite not present — skip silently
    # WR-03: same path guard as the public `eval` command — defence-in-depth
    if not eval_run_path.resolve().is_relative_to(evals_dir):
        return

    try:
        spec = importlib.util.spec_from_file_location("cv_tailor_eval_run", eval_run_path)
        if spec is None:  # IN-03: explicit None check for opaque AttributeError prevention
            return
        mod = importlib.util.module_from_spec(spec)
        sys.modules["cv_tailor_eval_run"] = mod
        spec.loader.exec_module(mod)

        cases = mod._load_cases()
        case_reports = []
        for case in cases:
            run_dir, results, notes = mod._evaluate_case(case, llm_judge=False)
            case_reports.append((case, run_dir, results, notes))

        report_path = mod._write_report(case_reports)
        total = sum(len(r) for _, _, r, _ in case_reports)
        passed = sum(1 for _, _, r, _ in case_reports for res in r if res.passed)
        failed = total - passed

        click.echo("")
        click.echo("─" * 60)
        if failed == 0:
            click.echo(f"Eval: {passed}/{total} Checks bestanden ✓")
        else:
            click.echo(f"Eval: {passed}/{total} Checks bestanden — {failed} Failure(s)")
        rel = report_path.relative_to(Path(__file__).resolve().parents[2])
        click.echo(f"Report: {rel}")
        click.echo("─" * 60)
    except Exception as exc:
        click.echo(f"\n[Eval übersprungen: {type(exc).__name__}: {exc}]", err=True)


@click.group()
@click.version_option(package_name="cv-tailor")
def cli() -> None:
    """cv-tailor — tailor a CV to a job posting via a multi-agent pipeline."""


@cli.command()
@click.option(
    "--cv",
    "cv_path",
    type=click.Path(path_type=Path),
    default=Path("data/standard_cv.md"),
    show_default=True,
    help="Path to the Standard-CV (Markdown).",
)
@click.option(
    "--zeugnisse",
    "zeugnis_dir",
    type=click.Path(path_type=Path),
    default=Path("data/zeugnisse"),
    show_default=True,
    help="Directory containing Zeugnis PDFs.",
)
@click.option(
    "--out",
    "out_path",
    type=click.Path(path_type=Path),
    default=Path("data/beleg_index.json"),
    show_default=True,
    help="Output path for beleg_index.json.",
)
@click.option(
    "--no-samples",
    is_flag=True,
    default=False,
    help="Skip the 10-sample console output.",
)
def bootstrap(cv_path: Path, zeugnis_dir: Path, out_path: Path, no_samples: bool) -> None:
    """Build the Beleg-Index from Standard-CV (Markdown) and Zeugnisse (PDFs).

    Reads data/standard_cv.md and data/zeugnisse/*.pdf, runs deterministic
    rule-based extraction plus LLM classification, and writes
    data/beleg_index.json. Prints 10 random samples for manual spot-check.
    """
    load_dotenv()
    from cv_tailor.llm import require_llm_environment

    try:
        require_llm_environment()
    except RuntimeError as exc:
        click.echo(f"Fehler: {exc}", err=True)
        sys.exit(1)

    # Local import to avoid loading litellm/yaml on every CLI invocation.
    from cv_tailor.beleg_index import (
        build_beleg_index,
        format_samples_for_display,
        write_beleg_index,
    )

    try:
        index = build_beleg_index(cv_path=cv_path, zeugnis_dir=zeugnis_dir)
        write_beleg_index(index, out_path)
    except FileNotFoundError as exc:
        click.echo(f"Fehler: {exc}", err=True)
        click.echo(
            "Hinweis: Lege deine Quelldateien an den Standardpfaden ab "
            "(data/standard_cv.md, data/zeugnisse/*.pdf) oder nutze --cv / --zeugnisse.",
            err=True,
        )
        sys.exit(1)
    except Exception as exc:
        click.echo(f"Unerwarteter Fehler: {type(exc).__name__}: {exc}", err=True)
        sys.exit(2)

    n_entries = len(index.get("entries", []))
    click.echo(f"Beleg-Index geschrieben: {out_path} ({n_entries} Einträge)")

    if not no_samples and n_entries > 0:
        click.echo("")
        click.echo(format_samples_for_display(index, n=10))


@cli.command(name="sync-portfolio")
@click.option(
    "--index",
    "index_path",
    type=click.Path(path_type=Path),
    default=Path("data/beleg_index.json"),
    show_default=True,
    help="Beleg-Index to append to.",
)
@click.option(
    "--portfolio",
    "portfolio_path",
    type=click.Path(path_type=Path),
    default=None,
    help="Portfolio Markdown (default: sources.portfolio from config.yaml).",
)
@click.option("--dry-run", is_flag=True, default=False, help="Nur zeigen, nichts schreiben.")
def sync_portfolio_cmd(index_path: Path, portfolio_path: Path | None, dry_run: bool) -> None:
    """Sync PORTFOLIO.md into the Beleg-Index (additive, keeps existing BELG-IDs).

    The portfolio is the living record of current work — own projects, model
    benchmarks, methodical patterns. Without this the pipeline only ever sees
    the hand-copied excerpt in the Standard-CV, which drifts.
    """
    load_dotenv()
    from cv_tailor.llm import require_llm_environment

    if not dry_run:
        try:
            require_llm_environment()
        except RuntimeError as exc:
            click.echo(f"Fehler: {exc}", err=True)
            sys.exit(1)

    from cv_tailor.portfolio_sync import sync_portfolio

    try:
        result = sync_portfolio(
            index_path=index_path, portfolio_path=portfolio_path, dry_run=dry_run
        )
    except FileNotFoundError as exc:
        click.echo(f"Fehler: {exc}", err=True)
        sys.exit(1)

    click.echo(f"Portfolio: {result['portfolio_path']}")
    click.echo(f"  Claims geparst:   {result['parsed']}")
    click.echo(f"  Alte entfernt:    {result['removed']}")
    if dry_run:
        click.echo(f"  (dry-run — nichts geschrieben; nächste ID BELG-{result['first_id']:03d})")
        return
    click.echo(f"  Neu hinzugefügt:  {result['added']} ab {result['first_id']}")
    click.echo(f"  Index gesamt:     {result['total']} Einträge")


@cli.command(name="refresh-index")
@click.option(
    "--in",
    "in_path",
    type=click.Path(path_type=Path),
    default=Path("data/beleg_index.json"),
    show_default=True,
    help="Input beleg_index.json to refresh.",
)
@click.option(
    "--cv",
    "cv_path",
    type=click.Path(path_type=Path),
    default=Path("data/standard_cv.md"),
    show_default=True,
    help="Current Standard-CV (Markdown) — verbatim source of truth.",
)
@click.option(
    "--out",
    "out_path",
    type=click.Path(path_type=Path),
    default=Path("data/beleg_index.json"),
    show_default=True,
    help="Output path (defaults to in-place overwrite).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Print a summary of what would change and write nothing.",
)
def refresh_index(in_path: Path, cv_path: Path, out_path: Path, dry_run: bool) -> None:
    """Deterministically refresh data/beleg_index.json against the current Standard-CV.

    LLM-free targeted transform: corrects drifted quelle_position for verbatim
    standard_cv entries, fixes BELG-040's dead tools list, adds the lost
    Software-&-Tools claims, and flags the 26 paraphrased Zusatzkontext entries
    with verbatim:false. Zeugnis entries are left byte-unchanged.
    """
    # Local imports (consistent with bootstrap) — no LLM env required.
    from cv_tailor.beleg_index import write_beleg_index
    try:
        from cv_tailor.beleg_index_refresh import (
            PARAPHRASED_IDS,
            is_verbatim,
            refresh_and_annotate,
        )
    except ImportError:
        # beleg_index_refresh trägt hartkodierte private Ingestion-Daten und
        # wird bewusst nicht in den Public-Showcase gesynct.
        click.echo(
            "Fehler: refresh-index ist im Public-Showcase nicht verfügbar "
            "(privates Ingestion-Modul).",
            err=True,
        )
        sys.exit(1)

    if not in_path.exists():
        click.echo(f"Fehler: Eingabe-Index nicht gefunden: {in_path}", err=True)
        sys.exit(1)
    if not cv_path.exists():
        click.echo(f"Fehler: Standard-CV nicht gefunden: {cv_path}", err=True)
        sys.exit(1)

    before = json.loads(in_path.read_text(encoding="utf-8"))
    after = refresh_and_annotate(before, cv_path)

    before_entries = before.get("entries", [])
    after_entries = after.get("entries", [])
    before_ids = {e["id"] for e in before_entries}
    after_ids = {e["id"] for e in after_entries}
    new_ids = sorted(after_ids - before_ids)

    before_pos = {e["id"]: e.get("quelle_position") for e in before_entries}
    positions_corrected = sum(
        1
        for e in after_entries
        if e["id"] in before_pos and e.get("quelle_position") != before_pos[e["id"]]
    )
    verbatim_false = sum(1 for e in after_entries if not is_verbatim(e))

    click.echo(f"Einträge:           {len(before_entries)} → {len(after_entries)}")
    click.echo(f"Positionen korr.:   {positions_corrected}")
    click.echo(f"verbatim:false:     {verbatim_false} (erwartet {len(PARAPHRASED_IDS)})")
    click.echo(f"Neue Tools-Einträge: {len(new_ids)} {new_ids}")
    upd = after.get("updated_stale_ids") or []
    if upd:
        click.echo(f"Aktualisiert (Zeile geändert):        {len(upd)} {upd}")
    stale = after.get("dropped_stale_ids") or []
    if stale:
        click.echo(
            f"Verworfen (nicht mehr im Standard-CV): {len(stale)} {stale}"
        )

    if dry_run:
        click.echo("[--dry-run] Es wurde nichts geschrieben.")
        return

    write_beleg_index(after, out_path)
    click.echo(f"Beleg-Index aktualisiert: {out_path}")


@cli.command()
@click.argument("stellenanzeige", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--ohne-personen",
    is_flag=True,
    default=False,
    help="Lauf trotz unvollständiger Personenrecherche starten (nur nach Alex' ausdrücklichem OK).",
)
def run(stellenanzeige: Path, ohne_personen: bool) -> None:
    """Start a tailoring run for the given job posting file."""
    load_dotenv()
    from cv_tailor.agents.analyst import run_analyst
    from cv_tailor.agents.factcheck import run_factcheck
    from cv_tailor.companion_docs import check_personen_completeness
    from cv_tailor.llm import require_llm_environment
    from cv_tailor.orchestrator import init_run, write_run_log_entry

    try:
        require_llm_environment()
    except RuntimeError as exc:
        click.echo(f"Fehler: {exc}", err=True)
        sys.exit(1)

    # Personen-Gate — before any token is spent. Supervisor and peer profiles
    # size the role; without them the analyst works blind (EnergyCo 2026-10-22).
    # Deliberately a flag, not click.confirm: a piped "y" for the later
    # profile-fit prompt must never wave this gate through.
    personen_gaps = check_personen_completeness(stellenanzeige)
    if personen_gaps and not ohne_personen:
        click.echo("STOPP: Personenrecherche unvollständig — Lauf nicht gestartet.", err=True)
        for gap in personen_gaps:
            click.echo(f"  - {gap}", err=True)
        click.echo(
            "\nPersonendatei ergänzen und neu starten, oder bewusst ohne starten:\n"
            f"  uv run cv-tailor run --ohne-personen {stellenanzeige}",
            err=True,
        )
        sys.exit(3)

    try:
        ctx = init_run(stellenanzeige)
        click.echo(f"Run gestartet: {ctx.run_id}")
        click.echo(f"  Verzeichnis: {ctx.run_dir}")

        write_run_log_entry(ctx.run_dir, "run", f"Stellenanzeige: {stellenanzeige}")
        if personen_gaps:
            write_run_log_entry(
                ctx.run_dir,
                "personen_check",
                f"Gestartet trotz {len(personen_gaps)} Lücke(n) (--ohne-personen): "
                + "; ".join(personen_gaps),
            )
        else:
            write_run_log_entry(ctx.run_dir, "personen_check", "Personenrecherche vollständig")

        click.echo("Analyst läuft …")
        analyse_path = run_analyst(ctx)
        click.echo(f"  01_analyse.md geschrieben ({analyse_path.stat().st_size} Bytes)")

        # Profile-Fit-Gate — deterministic LÜCKE-check on the analyst table.
        # Stops the run before the expensive writer-loop if the role has
        # critical gaps Alex can't fill without overstating.
        from cv_tailor.profile_fit import check_profile_fit, format_gaps_for_cli, has_critical_gaps
        fit_gaps = check_profile_fit(analyse_path)
        if fit_gaps:
            click.echo("")
            click.echo(format_gaps_for_cli(fit_gaps))
            default_continue = not has_critical_gaps(fit_gaps)
            if not click.confirm("Trotzdem fortfahren?", default=default_continue):
                click.echo("Abgebrochen — keine Token verbraucht für Writer-Loop.")
                write_run_log_entry(ctx.run_dir, "profile_fit", "Run vom User wegen Profile-Fit-Gaps abgebrochen")
                sys.exit(0)
            write_run_log_entry(
                ctx.run_dir,
                "profile_fit",
                f"User bestätigt trotz {len(fit_gaps)} Profile-Fit-Hinweis(en)",
            )

        click.echo("Faktencheck läuft …")
        has_gaps = run_factcheck(ctx)

        if has_gaps:
            click.echo("")
            click.echo("=" * 60)
            click.echo("PAUSE: Faktencheck hat Belegbarkeitslücken identifiziert.")
            click.echo(f"  Klärungsfragen: {ctx.run_dir}/02_klaerungsfragen.md")
            click.echo("")
            click.echo("Bitte lies die Klärungsfragen und führe dann aus:")
            click.echo("  uv run cv-tailor continue")
            click.echo("=" * 60)
            sys.exit(0)

        click.echo("Analyse abgeschlossen — keine Klärungsfragen.")
        click.echo("Writer-Schleife läuft (3 Abschnitte parallel, max 2 Runden je) …")
        from cv_tailor.agents.writer_loop import run_writer_loop
        final_path = run_writer_loop(ctx, progress_cb=click.echo)
        click.echo(f"  04_final_de.md geschrieben ({final_path.stat().st_size} Bytes)")
        write_run_log_entry(ctx.run_dir, "run", "Pipeline Phase 4 abgeschlossen")

        from cv_tailor.pipeline_stages import run_page_trim_if_needed
        run_page_trim_if_needed(ctx, progress_cb=click.echo)

        # Post-writer stages (Diff → Keyword-Marker → Translator →
        # Friendly-Copy → Quality-Snapshot) are bundled in
        # `pipeline_stages.run_postprocess_stages` and shared with the Web UI.
        from cv_tailor.pipeline_stages import run_postprocess_stages
        run_postprocess_stages(ctx, progress_cb=click.echo)
        write_run_log_entry(ctx.run_dir, "run", "Postprocess-Stages abgeschlossen")

        # PDF rendering via the manual CV template + headless Chromium.
        # Skip with CV_TAILOR_SKIP_PDF=1 if Playwright isn't installed or
        # the template moved. Overflow (>3 pages) writes a marker file
        # instead of producing a PDF.
        import os as _os
        if _os.environ.get("CV_TAILOR_SKIP_PDF") != "1":
            click.echo("PDF wird gerendert …")
            try:
                from cv_tailor.pdf_renderer import run_pdf_renderer
                pdfs = run_pdf_renderer(ctx)
                for pdf in pdfs:
                    click.echo(f"  {pdf.name} ({pdf.stat().st_size // 1024} KB)")
                if not pdfs:
                    click.echo("  Keine PDFs erzeugt (siehe _pdf_overflow_*.md oder Log)")
            except Exception as exc:
                click.echo(f"  PDF-Render übersprungen: {type(exc).__name__}: {exc}", err=True)

        coach_q = ctx.run_dir / "_coach_questions.md"
        if coach_q.exists():
            click.echo("")
            click.echo("─" * 60)
            click.echo("Der Coach hat offene Fragen — bitte vor dem Versenden prüfen:")
            click.echo(f"  {coach_q}")
            click.echo("─" * 60)

        redundancy = ctx.run_dir / "_redundancy.md"
        if redundancy.exists():
            click.echo("")
            click.echo("─" * 60)
            click.echo("Wortgleiche Wiederholungen zwischen Abschnitten gefunden:")
            click.echo(f"  {redundancy}")
            click.echo("─" * 60)

        idiom = ctx.run_dir / "_idiom.md"
        if idiom.exists():
            click.echo("")
            click.echo("─" * 60)
            click.echo("Englisch-Hinweise (mögliche Germanismen) — vor dem Versenden prüfen:")
            click.echo(f"  {idiom}")
            click.echo("─" * 60)

        translation_check = ctx.run_dir / "_translation_check.md"
        if translation_check.exists():
            click.echo("")
            click.echo("─" * 60)
            click.echo("Übersetzungs-Endprüfung hat Befunde — vor dem Versenden prüfen:")
            click.echo(f"  {translation_check}")
            click.echo("─" * 60)

        fc_open = [
            p
            for name in ("_factcheck_open_questions.md", "_factcheck_hinweise.md")
            if (p := ctx.run_dir / name).exists()
        ]
        if fc_open:
            click.echo("")
            click.echo("─" * 60)
            click.echo("Beratende Factcheck-Hinweise (haben nicht blockiert):")
            for hint_file in fc_open:
                click.echo(f"  {hint_file}")
            click.echo("─" * 60)

        _echo_factcheck_open(ctx.run_dir)

        _run_eval_suite_after_run()

    except FileNotFoundError as exc:
        click.echo(f"Fehler: {exc}", err=True)
        sys.exit(1)
    except Exception as exc:
        click.echo(f"Unerwarteter Fehler: {type(exc).__name__}: {exc}", err=True)
        sys.exit(2)


@cli.command()
@click.option("--host", default="127.0.0.1", show_default=True, help="Host for the local web UI.")
@click.option("--port", default=8765, show_default=True, type=int, help="Port for the local web UI.")
def web(host: str, port: int) -> None:
    """Start the local web interface for uploading job postings."""
    load_dotenv()
    from cv_tailor.web import serve

    serve(host=host, port=port)


def _echo_factcheck_open(run_dir: Path) -> None:
    """Closing message for open factcheck points (they lock the PDF)."""
    from cv_tailor.verify import FACTCHECK_OPEN_FILE, FACTCHECK_OPEN_STEP, factcheck_open_block

    if not factcheck_open_block(run_dir):
        return
    click.echo("")
    click.echo("─" * 60)
    click.echo("Faktencheck: Punkte sind noch OFFEN — kein PDF, bis sie erledigt sind:")
    click.echo(f"  {run_dir / FACTCHECK_OPEN_FILE}")
    click.echo("Nach Korrektur aller Punkte oder Alex' Akzept:")
    click.echo(f'  uv run cv-tailor stamp {FACTCHECK_OPEN_STEP} {run_dir.name} --note "…"')
    click.echo("─" * 60)


def _select_paused_run(paused: list[Path]) -> Path | None:
    """Show all paused runs, let user pick by number (or press Enter for #1)."""
    if len(paused) == 1:
        click.echo(f"Pausierter Lauf gefunden: {paused[0].name}")
        if not click.confirm("Diesen Lauf fortsetzen?", default=True):
            return None
        return paused[0]

    click.echo("Pausierte Läufe (neueste zuerst):")
    import os as _os
    from datetime import datetime as _dt
    for i, d in enumerate(paused, 1):
        mtime = _dt.fromtimestamp(_os.path.getmtime(d), tz=UTC)
        state = "Klärungsfragen offen" if (d / "02_klaerungsfragen.md").exists() and not (d / "02_antworten.md").exists() else "Writer unterbrochen"
        click.echo(f"  [{i}] {d.name}  ({state}, {mtime:%Y-%m-%d %H:%M})")
    choice = click.prompt(
        "Welcher Lauf? Nummer eingeben (oder Enter für 1, q zum Abbrechen)",
        default="1",
        show_default=False,
    ).strip().lower()
    if choice in ("q", "quit", "abort"):
        return None
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(paused):
            return paused[idx]
    except ValueError:
        pass
    click.echo("Ungültige Auswahl.", err=True)
    return None


@cli.command(name="continue")
def continue_() -> None:
    """Resume a paused run (interactive picker if multiple exist)."""
    load_dotenv()
    from cv_tailor.agents.factcheck import run_factcheck
    from cv_tailor.llm import require_llm_environment
    from cv_tailor.orchestrator import RunContext, find_paused_runs, resume_paused_run

    try:
        require_llm_environment()
    except RuntimeError as exc:
        click.echo(f"Fehler: {exc}", err=True)
        sys.exit(1)

    paused_list = find_paused_runs()
    if not paused_list:
        click.echo("Kein pausierter Lauf gefunden.")
        click.echo("Tipp: Führe zuerst 'uv run cv-tailor run <stellenanzeige>' aus.")
        sys.exit(1)

    paused_dir = _select_paused_run(paused_list)
    if paused_dir is None:
        click.echo("Abgebrochen.")
        sys.exit(0)

    # Profile-Fit-Gate auch beim Wiederaufnehmen erzwingen: `continue` lief
    # bisher ohne die Gate-Entscheidung aus `run` — ein am Gate abgebrochener
    # oder davor gecrashter Lauf konnte hier ungefragt in den teuren
    # Writer-Loop laufen. Bereits explizit bestätigte Läufe (Run-Log-Eintrag)
    # werden nicht erneut gefragt.
    from cv_tailor.orchestrator import write_run_log_entry
    from cv_tailor.profile_fit import (
        check_profile_fit,
        fit_confirmed_in_log,
        format_gaps_for_cli,
        has_critical_gaps,
    )
    fit_gaps = check_profile_fit(paused_dir / "01_analyse.md")
    run_log_path = paused_dir / "_run.log"
    run_log_text = run_log_path.read_text(encoding="utf-8") if run_log_path.exists() else ""
    if fit_gaps and has_critical_gaps(fit_gaps) and not fit_confirmed_in_log(run_log_text):
        click.echo("")
        click.echo(format_gaps_for_cli(fit_gaps))
        if not click.confirm("Trotzdem fortfahren?", default=False):
            click.echo("Abgebrochen — keine Token verbraucht für Writer-Loop.")
            write_run_log_entry(paused_dir, "profile_fit", "Continue vom User wegen Profile-Fit-Gaps abgebrochen")
            sys.exit(0)
        write_run_log_entry(
            paused_dir,
            "profile_fit",
            f"User bestätigt beim Continue trotz {len(fit_gaps)} Profile-Fit-Hinweis(en)",
        )

    try:
        # Two paused states (see find_paused_run docstring):
        # - Awaiting clarifications: prompt user for answers via stdin
        # - Writer interrupted: answers already on disk, skip the prompt
        answers_path = paused_dir / "02_antworten.md"
        klaerung_path = paused_dir / "02_klaerungsfragen.md"
        if klaerung_path.exists() and not answers_path.exists():
            resume_paused_run(paused_dir)
            click.echo("Antworten gespeichert. Analyse wird fortgesetzt …")
        else:
            click.echo("Writer-Phase wurde unterbrochen — Antworten bereits vorhanden, kein Prompt.")
            # Antworten, die direkt in 02_antworten.md editiert wurden (statt
            # über den interaktiven Prompt oder die Web-UI), gingen bisher am
            # Klärungs-Store vorbei. save_run_clarification ist idempotent —
            # bereits importierte run_ids werden übersprungen.
            if klaerung_path.exists() and answers_path.exists():
                from cv_tailor.clarifications import save_run_clarification
                if save_run_clarification(paused_dir):
                    click.echo("  Klärungsantworten in data/clarifications.json übernommen.")

        run_id = paused_dir.name
        # WR-07: read the original started_at from _run.log to preserve run metadata.
        # Fall back to the current time (resume time) only if the log is missing or unparseable.
        started_at = datetime.now(UTC).isoformat()
        run_log_path = paused_dir / "_run.log"
        if run_log_path.exists():
            import re as _re
            match = _re.search(r"\*\*Started:\*\*\s*(\S+)", run_log_path.read_text(encoding="utf-8"))
            if match:
                started_at = match.group(1)
        ctx = RunContext(run_id=run_id, run_dir=paused_dir, started_at=started_at)
        has_gaps = run_factcheck(ctx)

        if has_gaps:
            click.echo("Faktencheck findet noch offene Fragen — 02_klaerungsfragen.md aktualisiert.")
            click.echo("Bitte ergänze 02_antworten.md und starte danach erneut: uv run cv-tailor continue")
            sys.exit(0)
        else:
            click.echo("Analyse fortgesetzt — keine weiteren Klärungsfragen.")

        click.echo("Writer-Schleife läuft (3 Abschnitte parallel, max 2 Runden je) …")
        from cv_tailor.agents.writer_loop import run_writer_loop
        final_path = run_writer_loop(ctx, progress_cb=click.echo)
        click.echo(f"  04_final_de.md geschrieben ({final_path.stat().st_size} Bytes)")

        from cv_tailor.pipeline_stages import run_page_trim_if_needed
        run_page_trim_if_needed(ctx, progress_cb=click.echo)

        # Shared post-writer stages (siehe pipeline_stages.run_postprocess_stages).
        from cv_tailor.pipeline_stages import run_postprocess_stages
        run_postprocess_stages(ctx, progress_cb=click.echo)

        # PDF rendering via the manual CV template + headless Chromium.
        # Skip with CV_TAILOR_SKIP_PDF=1 if Playwright isn't installed or
        # the template moved. Overflow (>3 pages) writes a marker file
        # instead of producing a PDF.
        import os as _os
        if _os.environ.get("CV_TAILOR_SKIP_PDF") != "1":
            click.echo("PDF wird gerendert …")
            try:
                from cv_tailor.pdf_renderer import run_pdf_renderer
                pdfs = run_pdf_renderer(ctx)
                for pdf in pdfs:
                    click.echo(f"  {pdf.name} ({pdf.stat().st_size // 1024} KB)")
                if not pdfs:
                    click.echo("  Keine PDFs erzeugt (siehe _pdf_overflow_*.md oder Log)")
            except Exception as exc:
                click.echo(f"  PDF-Render übersprungen: {type(exc).__name__}: {exc}", err=True)

        coach_q = ctx.run_dir / "_coach_questions.md"
        if coach_q.exists():
            click.echo("")
            click.echo("─" * 60)
            click.echo("Der Coach hat offene Fragen — bitte vor dem Versenden prüfen:")
            click.echo(f"  {coach_q}")
            click.echo("─" * 60)

        redundancy = ctx.run_dir / "_redundancy.md"
        if redundancy.exists():
            click.echo("")
            click.echo("─" * 60)
            click.echo("Wortgleiche Wiederholungen zwischen Abschnitten gefunden:")
            click.echo(f"  {redundancy}")
            click.echo("─" * 60)

        idiom = ctx.run_dir / "_idiom.md"
        if idiom.exists():
            click.echo("")
            click.echo("─" * 60)
            click.echo("Englisch-Hinweise (mögliche Germanismen) — vor dem Versenden prüfen:")
            click.echo(f"  {idiom}")
            click.echo("─" * 60)

        translation_check = ctx.run_dir / "_translation_check.md"
        if translation_check.exists():
            click.echo("")
            click.echo("─" * 60)
            click.echo("Übersetzungs-Endprüfung hat Befunde — vor dem Versenden prüfen:")
            click.echo(f"  {translation_check}")
            click.echo("─" * 60)

        fc_open = [
            p
            for name in ("_factcheck_open_questions.md", "_factcheck_hinweise.md")
            if (p := ctx.run_dir / name).exists()
        ]
        if fc_open:
            click.echo("")
            click.echo("─" * 60)
            click.echo("Beratende Factcheck-Hinweise (haben nicht blockiert):")
            for hint_file in fc_open:
                click.echo(f"  {hint_file}")
            click.echo("─" * 60)

        _echo_factcheck_open(ctx.run_dir)

        _run_eval_suite_after_run()

    except Exception as exc:
        click.echo(f"Fehler beim Fortsetzen: {type(exc).__name__}: {exc}", err=True)
        sys.exit(2)


@cli.command(name="post-process")
@click.argument("run_id")
@click.option(
    "--en-ueberschreiben",
    is_flag=True,
    help="Von Hand geänderte EN-Fassung trotzdem neu übersetzen (Änderungen gehen verloren).",
)
def post_process(run_id: str, en_ueberschreiben: bool) -> None:
    """Run diff, keyword marker, translator, friendly copy and quality snapshot on an existing 04_final_de.md.

    Use this to complete a run that was blocked mid-pipeline (e.g. after a consistency
    blocker that was manually resolved).  The run must already have 04_final_de.md.
    """
    load_dotenv()
    from cv_tailor.llm import require_llm_environment
    from cv_tailor.orchestrator import RunContext

    try:
        require_llm_environment()
    except RuntimeError as exc:
        click.echo(f"Fehler: {exc}", err=True)
        sys.exit(1)

    run_dir = Path("runs") / run_id
    if not run_dir.exists():
        click.echo(f"Run-Verzeichnis nicht gefunden: {run_dir}", err=True)
        sys.exit(1)
    final_de = run_dir / "04_final_de.md"
    if not final_de.exists():
        click.echo(f"04_final_de.md fehlt in {run_dir} — bitte zuerst assemblen.", err=True)
        sys.exit(1)
    from cv_tailor.rework import hand_edited_translation

    edited = hand_edited_translation(run_dir)
    if edited is not None and not en_ueberschreiben:
        click.echo(
            f"{edited.name} ist von Hand geändert; eine neue Übersetzung würde das überschreiben. "
            "EN-Änderungen von Hand nachziehen oder mit --en-ueberschreiben "
            "bewusst neu übersetzen.",
            err=True,
        )
        sys.exit(1)

    import re as _re
    started_at = datetime.now(UTC).isoformat()
    run_log_path = run_dir / "_run.log"
    if run_log_path.exists():
        match = _re.search(r"\*\*Started:\*\*\s*(\S+)", run_log_path.read_text(encoding="utf-8"))
        if match:
            started_at = match.group(1)

    ctx = RunContext(run_id=run_id, run_dir=run_dir, started_at=started_at)

    click.echo(f"Post-Processing für {run_id} …")
    from cv_tailor.pipeline_stages import run_postprocess_stages
    results = run_postprocess_stages(ctx, progress_cb=click.echo)
    translated_path = results.get("translated_path")
    if translated_path:
        click.echo(f"  Übersetzung: {translated_path.name}")

    import os as _os
    if _os.environ.get("CV_TAILOR_SKIP_PDF") != "1":
        click.echo("PDF wird gerendert …")
        try:
            from cv_tailor.pdf_renderer import run_pdf_renderer
            pdfs = run_pdf_renderer(ctx)
            for pdf in pdfs:
                click.echo(f"  {pdf.name} ({pdf.stat().st_size // 1024} KB)")
            if not pdfs:
                click.echo("  Keine PDFs erzeugt (siehe _pdf_overflow_*.md oder Log)")
        except Exception as exc:
            click.echo(f"  PDF-Render übersprungen: {type(exc).__name__}: {exc}", err=True)

    click.echo("Post-Processing abgeschlossen.")
    _echo_factcheck_open(run_dir)
    _run_eval_suite_after_run()


@cli.group()
def clarifications() -> None:
    """Manage persisted clarification answers."""


@clarifications.command(name="status")
def clarifications_status() -> None:
    """Show how many clarification entries are stored."""
    from cv_tailor.clarifications import count_clarifications

    click.echo(f"Gespeicherte Klärungen: {count_clarifications()}")


@clarifications.command(name="import-run")
@click.argument("run_id")
def clarifications_import_run(run_id: str) -> None:
    """Import 02_klaerungsfragen.md + 02_antworten.md from a run."""
    from cv_tailor.clarifications import save_run_clarification

    run_dir = Path("runs") / run_id
    if not run_dir.exists():
        click.echo(f"Run nicht gefunden: {run_dir}", err=True)
        sys.exit(1)
    if save_run_clarification(run_dir):
        click.echo(f"Klärung importiert: {run_id}")
    else:
        click.echo(f"Keine neue Klärung importiert: {run_id}")


@clarifications.command(name="migrate-topics")
def clarifications_migrate_topics() -> None:
    """Backfill the `topics` field on pre-migration clarifications entries.

    Idempotent — entries that already carry a non-empty topics list are
    left untouched. Run once after upgrading to topic-gated clarifications.
    """
    from cv_tailor.clarifications import migrate_topics

    result = migrate_topics()
    click.echo(f"Topics-Migration: {result['updated']}/{result['total']} Einträge aktualisiert.")


@cli.command(name="rework")
@click.argument("run_id")
def rework(run_id: str) -> None:
    """Nacharbeit messen: Pipeline-Rohfassung gegen die aktuelle Übergabe-Fassung.

    Läuft automatisch beim PDF-Render; hier für Übergaben ohne PDF oder zum
    Nachmessen. Schreibt die Werte in den Quality-Snapshot des Laufs.
    """
    from cv_tailor.rework import record_rework

    run_dir = Path("runs") / run_id
    if not run_dir.is_dir():
        click.echo(f"Lauf nicht gefunden: {run_id}", err=True)
        sys.exit(2)
    metrics = record_rework(run_dir)
    if metrics is None:
        click.echo("Keine Messung möglich: Rohfassung oder finaler CV fehlt.")
        return
    click.echo(
        f"{run_id}: {metrics['rework_kept_pct']:.0f} % Pipeline-Text unverändert übernommen, "
        f"{metrics['rework_word_delta']:+d} Wörter "
        f"({metrics['rework_raw_words']} → {metrics['rework_final_words']}), "
        f"Basis: {metrics['rework_raw_source']}"
    )
    if metrics["fact_limits_raw"] is not None:
        click.echo(
            f"Faktengrenzen-Treffer: Rohfassung {metrics['fact_limits_raw']}, "
            f"Übergabe {metrics['fact_limits_final']}"
        )


@cli.command(name="check-claims")
@click.argument("target")
def check_claims(target: str) -> None:
    """Faktengrenzen-Check für einen Lauf (Run-ID) oder eine Markdown-Datei.

    Für die Prüfung nach Handkorrekturen: der Writer-Loop prüft nur die
    Pipeline-Entwürfe. Exit 1 bei Treffern, damit es sich verketten lässt.
    """
    from cv_tailor.fact_limits import (
        check_files,
        format_report,
        load_fact_limits,
        load_station_rules,
        rule_conflicts,
        write_run_report,
    )

    limits = load_fact_limits()
    if not limits:
        click.echo("Keine Faktengrenzen definiert (data/fact_limits.yaml fehlt).")
        return
    conflicts = rule_conflicts(limits, load_station_rules())
    if conflicts:
        click.echo("data/fact_limits.yaml widerspricht sich:")
        for conflict in conflicts:
            click.echo(f"  - {conflict}")
        sys.exit(1)
    run_dir = Path("runs") / target
    if run_dir.is_dir():
        report, count = write_run_report(run_dir, limits)
        if report is None:
            click.echo(f"{target}: keine Faktengrenze verletzt.")
            return
        click.echo(report.read_text(encoding="utf-8"))
        sys.exit(1)
    path = Path(target)
    if not path.is_file():
        click.echo(f"Weder Lauf noch Datei: {target}", err=True)
        sys.exit(2)
    results = check_files([path], limits)
    if not any(results.values()):
        click.echo(f"{path.name}: keine Faktengrenze verletzt.")
        return
    click.echo(format_report(results))
    sys.exit(1)


@cli.command(name="render-pdf")
@click.argument("run_id")
@click.option("--ohne-foto", is_flag=True, help="Template ohne Portrait (z. B. Arbeitgeber, die auf Fotos verzichten).")
def render_pdf(run_id: str, ohne_foto: bool) -> None:
    """PDF eines Laufs rendern (nur auf Alex' Go, nach `verify`).

    Eigener Befehl, damit nur er ausserhalb der Sandbox laufen darf
    (`sandbox.excludedCommands`): Chromium braucht eine Mach-Anmeldung, die
    die macOS-Sandbox nicht erlaubt. Ändert keinen Text; schreibt nur PDF,
    Seitenzählung und ATS-Bericht in den Lauf.
    """
    from cv_tailor.orchestrator import RunContext
    from cv_tailor.pdf_renderer import (
        TEMPLATE_OHNE_FOTO_PATH,
        TEMPLATE_PATH,
        FaktencheckOffen,
        run_pdf_renderer,
    )

    run_dir = (Path("runs") / run_id).resolve()
    runs_root = Path("runs").resolve()
    if not run_dir.is_dir() or runs_root not in run_dir.parents:
        click.echo(f"Lauf nicht gefunden: {run_id}", err=True)
        sys.exit(2)
    template = TEMPLATE_OHNE_FOTO_PATH if ohne_foto else TEMPLATE_PATH
    if not template.is_file():
        click.echo(f"Template fehlt: {template.name}", err=True)
        sys.exit(2)
    ctx = RunContext(run_id=run_dir.name, run_dir=run_dir, started_at="")
    try:
        written = run_pdf_renderer(ctx, template_path=template)
    except FaktencheckOffen as exc:
        click.echo(f"Kein PDF: {exc}", err=True)
        sys.exit(1)
    if not written:
        click.echo("Kein PDF geschrieben (siehe _run.log, z. B. mehr als drei Seiten).", err=True)
        sys.exit(1)
    for path in written:
        click.echo(f"PDF: {path}")


@cli.command(name="verify")
@click.argument("run_id")
@click.option("--no-pages", is_flag=True, help="Seitentest überspringen (rendert headless, ~10 s).")
def verify(run_id: str, no_pages: bool) -> None:
    """Alle deterministischen Checks eines Laufs in fester Reihenfolge, plus Stempel.

    Vorrang von oben nach unten: Fakten, Länge und Seiten, Stil, ATS, Redundanz.
    Vor jedem PDF-Render ausführen; Exit 1 bei FAIL (auch bei veraltetem Stempel).
    """
    from cv_tailor.verify import format_table, run_verify

    run_dir = Path("runs") / run_id
    if not run_dir.is_dir():
        click.echo(f"Lauf nicht gefunden: {run_id}", err=True)
        sys.exit(2)
    results = run_verify(run_dir, with_pages=not no_pages)
    click.echo(format_table(results))
    if any(r.status == "FAIL" for r in results):
        sys.exit(1)


@cli.command(name="stamp")
@click.argument("step")
@click.argument("run_id")
@click.option("--note", default="", help="Kurzer Vermerk, z. B. was geändert wurde.")
def stamp(step: str, run_id: str, note: str) -> None:
    """Stempelt einen manuellen Schritt mit dem Hash des aktuellen Endtexts.

    Schritte: naturalisation, ki-stil-check, quellenabgleich, chatgpt,
    faktencheck-offen. `verify` meldet, wenn der Text nach einem Pflicht-Stempel
    (ki-stil-check, quellenabgleich) noch geändert wurde.

    faktencheck-offen (--note Pflicht) hebt die PDF-Sperre aus
    `_factcheck_offen.md` auf und heisst: Alex hat die Punkte akzeptiert, oder
    sie sind alle korrigiert. Claude setzt ihn nur auf Alex' ausdrückliches Wort
    oder nach belegter Korrektur aller Punkte. Jede Textänderung macht ihn
    ungültig.
    """
    from cv_tailor.verify import STEPS, write_stamp

    run_dir = Path("runs") / run_id
    if not run_dir.is_dir():
        click.echo(f"Lauf nicht gefunden: {run_id}", err=True)
        sys.exit(2)
    if step not in STEPS:
        click.echo(f"Unbekannter Schritt: {step} (erlaubt: {', '.join(STEPS)})", err=True)
        sys.exit(2)
    try:
        entry = write_stamp(run_dir, step, note)
    except ValueError as exc:
        click.echo(f"Fehler: {exc}", err=True)
        sys.exit(2)
    click.echo(f"{step} gestempelt ({entry['time']}, Hash {entry['hash'][:10]}…)")


@cli.command(name="ats-check")
@click.argument("run_id")
def ats_check(run_id: str) -> None:
    """ATS-Check für einen Lauf: Begriffe aus der Analyse und PDF-Lesbarkeit.

    Report-only (`_ats.md`). Für die Prüfung nach Handkorrekturen und nach dem
    PDF-Render; Exit 1 bei Befunden, Hinweise sind Information.
    """
    from cv_tailor.ats_check import write_ats_report

    run_dir = Path("runs") / run_id
    if not run_dir.is_dir():
        click.echo(f"Lauf nicht gefunden: {run_id}", err=True)
        sys.exit(2)
    report, befunde, hinweise = write_ats_report(run_dir)
    click.echo(report.read_text(encoding="utf-8"))
    click.echo(f"{befunde} Befunde, {hinweise} Hinweise")
    if befunde:
        sys.exit(1)


@cli.command(name="quality-trend")
@click.option("--last", "last_n", type=int, default=10, help="Anzahl der letzten Runs in der Tabelle.")
@click.option("--backfill", is_flag=True, help="Snapshots für alle bisherigen Runs nachträglich erzeugen.")
def quality_trend(last_n: int, backfill: bool) -> None:
    """Zeigt Kosten- und Qualitäts-Metriken der letzten Runs als Trendtabelle.

    Spalten: cost (USD), calls (LLM-Aufrufe), v2 (Sections in Runde 2),
    fc-veto (Faktencheck-Vetos), cons (Konsistenz-Findings), cache% (Cache-Hit),
    summary-w (Summary-Wörter), diff-rows (Diff-Zeilen), fit-warn (Profil-Fit-
    Warnung), kept% (Pipeline-Text unverändert bis zur Übergabe, ~ = Näherung
    über Writer-Iterationen), FG roh→final (Faktengrenzen-Treffer). Regressionen
    gegen den trailing-Median werden separat geflagt.
    """
    from cv_tailor.quality_snapshot import (
        capture_run_snapshot,
        detect_regressions,
        format_trend_table,
        load_snapshots,
    )
    from cv_tailor.rework import record_rework

    if backfill:
        runs_root = Path("runs")
        if not runs_root.exists():
            click.echo("Keine Runs gefunden.")
            return
        captured = 0
        for d in sorted(runs_root.iterdir()):
            if not d.is_dir() or d.name.startswith("_"):
                continue
            if not (d / "04_final_de.md").exists():
                continue
            try:
                capture_run_snapshot(d)
                captured += 1
                # Rework too: older runs fall back to the .bak.writer backup or
                # the writer iterations (marked ~ in the kept% column).
                record_rework(d)
            except Exception as exc:
                click.echo(f"Skip {d.name}: {exc}", err=True)
        click.echo(f"Backfill abgeschlossen: {captured} Snapshots erzeugt/aktualisiert.\n")

    snaps = load_snapshots(limit=last_n)
    click.echo(format_trend_table(snaps))
    findings = detect_regressions()
    if findings:
        click.echo("\nRegression-Findings (latest vs. trailing median):")
        for f in findings:
            median = f.get("median") if f.get("median") not in (None, 0) else "—"
            delta = f.get("delta_pct")
            delta_str = f" ({delta:+.1f}%)" if delta is not None else ""
            click.echo(f"  • {f['metric']}: {f['latest']} vs. Median {median}{delta_str}")
    else:
        click.echo("\nKeine Qualitäts-Regression entdeckt.")


@cli.command()
@click.argument("run_id", required=False)
@click.option("--errors", is_flag=True, help="Show only errors from the last 30 days.")
def logs(run_id: str | None, errors: bool) -> None:
    """Show structured logs for a run, or recent errors with --errors."""
    if run_id and not errors:
        run_log_path = Path("runs") / run_id / "_run.log"
        if not run_log_path.exists():
            click.echo(f"Kein Lauf-Log gefunden: {run_log_path}", err=True)
            sys.exit(1)
        click.echo(run_log_path.read_text(encoding="utf-8"))
        sys.exit(0)

    logs_root = Path("logs")
    if not logs_root.exists():
        click.echo("Keine Logs gefunden (logs/ Verzeichnis existiert nicht).")
        sys.exit(1)

    filename = "errors.jsonl" if errors else "llm_calls.jsonl"
    cutoff = datetime.now(UTC) - timedelta(days=30) if errors else None

    records = []
    for month_dir in sorted(logs_root.iterdir()):
        if not month_dir.is_dir():
            continue
        jsonl_path = month_dir / filename
        if not jsonl_path.exists():
            continue
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if run_id and record.get("run_id") != run_id:
                continue
            if cutoff:
                ts = record.get("timestamp", "")
                try:
                    record_dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                    if record_dt < cutoff:
                        continue
                except (ValueError, AttributeError):
                    pass
            records.append(record)

    if not records:
        if errors:
            click.echo("Keine Fehler in den letzten 30 Tagen gefunden.")
        elif run_id:
            click.echo(f"Keine Log-Einträge für run_id={run_id!r} gefunden.")
        else:
            click.echo("Keine Log-Einträge gefunden.")
        sys.exit(0)

    click.echo(f"\n{'Fehler-Log' if errors else 'LLM-Calls'}: {len(records)} Einträge\n")
    click.echo("-" * 80)
    for r in records:
        if errors:
            click.echo(
                f"[{r.get('timestamp', '?')[:19]}] {r.get('agent', '?')} | "
                f"{r.get('phase', '?')} | run={r.get('run_id', '?')}\n"
                f"  Fehler: {r.get('error', '?')}"
            )
        else:
            status_marker = "OK" if r.get("status") == "success" else "ERR"
            click.echo(
                f"[{r.get('timestamp', '?')[:19]}] {status_marker} | "
                f"{r.get('agent', '?')} | {r.get('model', '?')} | "
                f"in={r.get('input_tokens', 0)} out={r.get('output_tokens', 0)} | "
                f"${r.get('cost_usd', 0.0):.4f} | {r.get('duration_ms', 0)}ms"
            )
        click.echo("-" * 80)


@cli.command()
@click.option("--judge", is_flag=True, help="Run optional LLM-as-Judge rubric checks.")
def eval(judge: bool) -> None:
    """Run the eval suite against evals/cases/."""
    import importlib.util

    evals_dir = (Path(__file__).parents[2] / "evals").resolve()
    eval_run_path = evals_dir / "run.py"
    # CR-07: use importlib to load by absolute path — avoids sys.path manipulation
    # and ensures we only ever load the known run.py from the verified evals/ directory.
    if not eval_run_path.exists():
        click.echo(f"Eval-Suite nicht gefunden: {eval_run_path}", err=True)
        sys.exit(1)
    if not eval_run_path.resolve().is_relative_to(evals_dir):
        click.echo("Eval-Pfad ist ungültig.", err=True)
        sys.exit(1)
    try:
        spec = importlib.util.spec_from_file_location("cv_tailor_eval_run", eval_run_path)
        if spec is None:  # IN-03: guard against opaque AttributeError on module_from_spec(None)
            click.echo("Eval-Suite konnte nicht geladen werden (spec ist None).", err=True)
            sys.exit(1)
        module = importlib.util.module_from_spec(spec)
        # Register in sys.modules before exec_module so @dataclass __module__ lookup works
        # on Python 3.14+ (sys.modules.get(cls.__module__) must not return None).
        sys.modules["cv_tailor_eval_run"] = module
        spec.loader.exec_module(module)
        exit_code = module.main(llm_judge=judge)
        sys.exit(exit_code or 0)
    except Exception as exc:
        click.echo(f"Eval-Suite Fehler: {type(exc).__name__}: {exc}", err=True)
        sys.exit(1)


@cli.command()
@click.option("--days", type=int, default=7, show_default=True, help="Läufe älter als N Tage gelten als verwaist.")
@click.option("--archive/--delete", "archive", default=True, show_default=True, help="In runs/_archived/ verschieben statt löschen.")
@click.option("--yes", is_flag=True, default=False, help="Bestätigung überspringen (für Skripte).")
def cleanup(days: int, archive: bool, yes: bool) -> None:
    """Verwaiste, unvollständige Läufe finden und archivieren oder löschen.

    Ein Lauf gilt als verwaist, wenn er KEIN 04_final_de.md hat UND seit
    mehr als N Tagen nicht modifiziert wurde. Verbleibt 04_final_de.md
    NICHT, ist die Pipeline nicht durchgelaufen — entweder Klärungsfragen
    nie beantwortet oder Server mittendrin abgebrochen.
    """
    import os as _os
    import shutil as _shutil
    import time as _time

    runs_root = Path("runs")
    if not runs_root.exists():
        click.echo("Kein runs/-Verzeichnis vorhanden.")
        return

    cutoff = _time.time() - days * 86400
    candidates: list[tuple[Path, float, str]] = []
    for d in runs_root.iterdir():
        if not d.is_dir() or d.name.startswith("_"):
            continue
        if (d / "04_final_de.md").exists():
            continue  # complete
        # WR-09: directory mtime updates only on add/remove, not on file edits.
        # Use the most recent file mtime inside the run so a paused run where
        # the user just dropped 02_antworten.md is not falsely archived.
        try:
            file_mtimes = [p.stat().st_mtime for p in d.rglob("*") if p.is_file()]
        except OSError:
            file_mtimes = []
        mtime = max(file_mtimes) if file_mtimes else _os.path.getmtime(d)
        if mtime > cutoff:
            continue  # too recent
        # Classify why it's orphaned
        if not (d / "01_analyse.md").exists():
            reason = "Analyse fehlt"
        elif (d / "02_klaerungsfragen.md").exists() and not (d / "02_antworten.md").exists():
            reason = "Klärungsfragen nicht beantwortet"
        else:
            reason = "Writer unterbrochen"
        candidates.append((d, mtime, reason))

    if not candidates:
        click.echo(f"Keine verwaisten Läufe älter als {days} Tage gefunden.")
        return

    candidates.sort(key=lambda t: t[1])
    from datetime import datetime as _dt
    click.echo(f"Verwaiste Läufe (älter als {days} Tage, kein 04_final_de.md):")
    for d, mtime, reason in candidates:
        ts = _dt.fromtimestamp(mtime, tz=UTC)
        click.echo(f"  - {d.name}  ({reason}, {ts:%Y-%m-%d})")

    action = "archivieren" if archive else "löschen"
    if not yes and not click.confirm(f"\n{len(candidates)} Lauf/Läufe {action}?", default=False):
        click.echo("Abgebrochen.")
        return

    archive_root = runs_root / "_archived"
    if archive:
        archive_root.mkdir(exist_ok=True)

    for d, _mtime, _reason in candidates:
        try:
            if archive:
                target = archive_root / d.name
                if target.exists():
                    target = archive_root / f"{d.name}.{int(_time.time())}"
                _shutil.move(str(d), str(target))
                click.echo(f"  → archiviert: {d.name}")
            else:
                _shutil.rmtree(d)
                click.echo(f"  → gelöscht: {d.name}")
        except OSError as exc:
            click.echo(f"  ✗ Fehler bei {d.name}: {exc}", err=True)

    click.echo(f"\nFertig. {len(candidates)} Lauf/Läufe verarbeitet.")


if __name__ == "__main__":
    cli()
