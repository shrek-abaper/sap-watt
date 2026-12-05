"""Requirement delivery evidence command group."""
import os
import sys

import click


def register(shared):
    cli = shared.cli
    errors = shared.errors
    handlers = shared.handlers

    @cli.group("delivery", help_group=shared._TRANSPORT_HELP, help_order=60,
               short_help="Assemble explicit requirement delivery evidence.")
    def delivery_group():
        """Local packaging only: no SAP calls, test replay or release authorization."""

    @delivery_group.command("pack")
    @click.argument("requirement")
    @click.option("--transport", "transports", multiple=True, required=True)
    @click.option("--asset", "assets", multiple=True, required=True, help="KIND=PATH; see executor reference.")
    @click.option("--target-fingerprint", required=True, callback=lambda _c, _p, v: shared._sha256_option(v))
    @click.option("--require-kind", "required", multiple=True,
                  type=click.Choice(["transport", "source", "diff", "unit", "quality",
                                     "configuration", "diagnosis", "git", "change-set"]),
                  default=("transport", "source", "unit", "quality", "git"))
    @click.option("--max-age-hours", type=click.IntRange(1, 8760), default=168)
    @click.option("--output-file", required=True, type=click.Path(dir_okay=False))
    def delivery_pack(requirement, transports, assets, target_fingerprint, output_file, **options):
        """Verify imported manifests/hashes and environment/TR binding; incomplete packages exit 1."""
        from sap_adt.evidence import delivery
        if os.path.lexists(output_file):
            shared._gate(errors.BAD_REQUEST, "Delivery output already exists")
        try:
            data = delivery.pack(requirement, transports, assets, target_fingerprint, output_file, **options)
        except Exception as exc:
            shared._emit_error(errors.classify(exc))
        shared._output(handlers.AdtResult(
            kind="scalar", data=data, meta={"partial": bool(data["evidence_gaps"])}))
        if data["evidence_gaps"]:
            sys.exit(1)
