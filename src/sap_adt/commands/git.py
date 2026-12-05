"""Local Git and TR traceability command group."""
import os
import sys

import click


def register(shared):
    cli = shared.cli
    errors = shared.errors
    handlers = shared.handlers

    @cli.group("git", help_group=shared._HISTORY_HELP, help_order=50,
               short_help="Inspect local Git and explicit TR/file mappings.")
    def git_group():
        """Optional read-only local bridge; no remote Git calls or SAP serialization claims."""

    @git_group.command("status")
    @click.option("--repo", required=True, type=click.Path(exists=True, file_okay=False))
    def git_status(repo):
        """Read local Git state without refreshing the index or running filesystem monitors."""
        from sap_adt.git import bridge as git_bridge
        try:
            shared._output(handlers.AdtResult(kind="scalar", data=git_bridge.status(repo)))
        except Exception as exc:
            shared._emit_error(errors.classify(exc))

    def _git_mapping_options(command):
        for option in (
            click.argument("trkorr"),
            click.option("--repo", required=True, type=click.Path(exists=True, file_okay=False)),
            click.option("--mapping-file", required=True, type=click.Path(exists=True, dir_okay=False)),
            click.option("--commit", default=None, help="One explicit commit; otherwise use working-tree/index changes."),
            click.option("--verify-transport", is_flag=True, help="Read current SAP transport/task membership."),
        ):
            command = option(command)
        return command

    def _git_evidence(output_file=None, **options):
        from sap_adt.git import bridge as git_bridge
        if output_file and os.path.lexists(output_file):
            shared._gate(errors.BAD_REQUEST, "Git export already exists")
        config = None
        if options["verify_transport"]:
            config = shared._load_config()
            shared._require_config(config)
        try:
            data = (git_bridge.export(output_file=output_file, config=config, **options)
                    if output_file else git_bridge.mapping(config=config, **options))
        except Exception as exc:
            shared._emit_error(errors.classify(exc))
        shared._output(handlers.AdtResult(
            kind="scalar", data=data, meta={"partial": bool(data["evidence_gaps"])}))
        if data["evidence_gaps"]:
            sys.exit(1)

    @git_group.command("map")
    @_git_mapping_options
    def git_map(repo, **options):
        """Map explicit repository files to transport object identities; optional live membership check."""
        _git_evidence(path=repo, **options)

    @git_group.command("trace")
    @click.argument("trkorr")
    @click.option("--repo", required=True, type=click.Path(exists=True, file_okay=False))
    @click.option("--mapping-file", required=True, type=click.Path(exists=True, dir_okay=False))
    @click.option("--commit", default=None, help="One Git revision whose ancestry and changed files bind the trace.")
    @click.option("--history-limit", type=click.IntRange(1, 100), default=20, show_default=True)
    @click.option("--output-file", type=click.Path(dir_okay=False), help="Write exclusive JSON evidence for delivery pack.")
    def git_trace(trkorr, repo, mapping_file, commit, history_limit, output_file):
        """Join local file/commit history with current TR membership in both directions."""
        from sap_adt.evidence import artifacts
        from sap_adt.git import bridge as git_bridge
        config = shared._load_config()
        shared._require_config(config)
        if output_file and os.path.lexists(output_file):
            shared._gate(errors.BAD_REQUEST, "Git trace output already exists")
        try:
            data = git_bridge.trace(repo, trkorr, mapping_file, config=config,
                                    commit=commit, history_limit=history_limit)
            if output_file:
                data["evidence_file"] = artifacts.write_json(output_file, data)
        except Exception as exc:
            shared._emit_error(errors.classify(exc))
        shared._output(handlers.AdtResult(
            kind="scalar", data=data, meta={"partial": bool(data["evidence_gaps"])}))
        if data["evidence_gaps"]:
            sys.exit(1)

    @git_group.command("export")
    @_git_mapping_options
    @click.option("--output-file", required=True, type=click.Path(dir_okay=False))
    def git_export(repo, **options):
        """Export changed mapped files and existing abapGit config; no invented serializer output."""
        _git_evidence(path=repo, **options)
