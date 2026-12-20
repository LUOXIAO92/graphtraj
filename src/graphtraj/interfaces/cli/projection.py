"""Project shared operation material and constraints onto existing Click forms."""

from __future__ import annotations

from copy import copy
import json
from pathlib import Path
from typing import Any

import click
import yaml

from graphtraj.interfaces.gateway import _validate, argument_errors, handle_request, schema_errors
from graphtraj.interfaces.tools import TOOLS, ToolResult


def format_document(document: Any, *, as_json: bool = False) -> str:
    """Render one structured CLI result document as formatted UTF-8 JSON or YAML."""
    if as_json:
        return json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def invoke_tool(feature: str, arguments: dict[str, Any], **context: Any) -> ToolResult:
    """Validate decoded CLI arguments before invoking the existing business handler.

    Host-only inputs (Main transport and retained swarm files) remain outside
    the schema. Missing manual material never prevents execution.
    """
    if feature == "swarm" and "input_file" in context:
        try:
            arguments = yaml.safe_load(context["input_file"].read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError) as error:
            raise click.BadParameter(str(error), param_hint="--swarm-input") from error
    # The same schema and feature-level checks as the tool, all reported at once.
    # A schema problem stays a usage error (exit 2); a feature's own problem is
    # raised as the refusal its command already renders (exit 1): delivery
    # commands render RunnerError documents, other graphtraj commands ValueError text.
    errors = argument_errors(feature, arguments)
    if errors:
        message = "; ".join(f"{error['path']}: {error['reason']}" for error in errors)
        if schema_errors(arguments, TOOLS[feature].input_schema, "arguments"):
            raise click.UsageError(message)
        if TOOLS[feature].cli_path[:2] == ("graphtraj", "delivery"):
            from graphtraj.execution.runner_models import RunnerError

            raise RunnerError("invalid-input", message)
        raise ValueError(message)
    from graphtraj.interfaces.hosted_cli import forward_cli

    forwarded = forward_cli(feature, arguments, context.get('cwd') or Path.cwd())
    if forwarded is not None:
        if forwarded.failed and 'error' in forwarded.document:
            error = forwarded.document['error']
            raise click.ClickException(str(error['message'] if isinstance(error, dict) else error))
        return forwarded
    return TOOLS[feature].handler(arguments, **context)


class SchemaType(click.ParamType):
    """Keep Click conversion while enforcing the shared scalar constraints."""

    def __init__(self, schema: dict[str, Any], original: click.ParamType) -> None:
        """Select native scalar conversion, preserving unprocessed command words."""
        self.schema = schema
        kind = schema.get("type")
        if isinstance(kind, list):
            kind = next((item for item in kind if item != "null"), None)
        self.base = original if original is click.UNPROCESSED else {
            "string": click.STRING, "integer": click.INT,
            "number": click.FLOAT, "boolean": click.BOOL,
        }.get(kind, original)
        self.name = (
            "|".join(str(item) for item in schema["enum"] if item is not None)
            if "enum" in schema else self.base.name
        )

    def convert(self, value: Any, param: click.Parameter | None, ctx: click.Context | None) -> Any:
        """Convert one CLI scalar and reject values outside the shared schema."""
        converted = self.base.convert(value, param, ctx)
        try:
            _validate(converted, self.schema, param.name if param else "argument")
        except ValueError as error:
            self.fail(str(error), param, ctx)
        return converted


class OperationCommand(click.Command):
    """Render and parse one operation using its current shared definition."""

    def __init__(self, *args: Any, feature: str, **kwargs: Any) -> None:
        """Bind a stable feature identifier without snapshotting its schema."""
        self.feature = feature
        super().__init__(*args, **kwargs)
        self.name = TOOLS[feature].cli_path[-1]

    def invoke(self, ctx: click.Context) -> Any:
        """Open Runner resources only after Click has handled help and parsing."""
        tool = TOOLS[self.feature]
        if tool.cli_path[:2] == ("graphtraj", "delivery") and self.feature not in {
            "parent_status", "session_reports",
        }:
            from graphtraj.interfaces.cli.delivery import _budget_notices

            ctx.with_resource(_budget_notices())
        return super().invoke(ctx)

    def get_short_help_str(self, limit: int = 45) -> str:
        """Use the common short description in parent command listings."""
        return click.utils.make_default_short_help(TOOLS[self.feature].description, limit)

    def get_params(self, ctx: click.Context) -> list[click.Parameter]:
        """Project constraints while retaining file, positional and repeated forms."""
        tool = TOOLS[self.feature]
        properties = tool.input_schema.get("properties", {})
        required = tool.input_schema.get("required", [])
        # An input reachable through two CLI forms is required by the shared
        # schema check, not by either form alone.
        mapped = [name for name, _ in tool.cli_parameters.values()]
        required = [name for name in required if mapped.count(name) < 2]
        parameters = []
        for original in super().get_params(ctx):
            parameter = copy(original)
            name, encoding = tool.cli_parameters.get(parameter.name, (parameter.name, "value"))
            schema = properties.get(name, {})
            if parameter.name == "help":
                parameters.append(parameter)
                continue
            if encoding == "value":
                parameter.required = name in required
                if "default" in schema:
                    parameter.default = schema["default"]
                scalar = (
                    schema.get("items", {})
                    if parameter.multiple or parameter.nargs == -1 else schema
                )
                # Flags keep their type: Click may derive boolean-flag parsing,
                # including a --no- secondary option, from it.
                if not (isinstance(parameter, click.Option) and parameter.is_flag):
                    parameter.type = SchemaType(scalar, parameter.type)
            elif name:
                parameter.required = name in required
            if isinstance(parameter, click.Option) and encoding != "json":
                if not (encoding == "yaml" and parameter.help):
                    parameter.help = schema.get("description") or parameter.help or ""
                parameter.show_default = True
            parameters.append(parameter)
        return parameters

    def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        """Render requested usage from the registered material and schema."""
        document = handle_request({"action": "describe", "feature": self.feature}).document
        formatter.write_paragraph()
        formatter.write_text(document["description"])
        if document.get("manual_ref"):
            try:
                manual = Path(document["manual_ref"]).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                document["error"] = str(error)
            else:
                formatter.write_paragraph()
                formatter.write_text(manual)
        if document.get("error"):
            formatter.write_paragraph()
            formatter.write_text(document["error"])
        tool = TOOLS[self.feature]
        with formatter.section("Parameters"):
            for parameter in self.get_params(ctx):
                if parameter.name in {"help", "as_json"} or getattr(parameter, "hidden", False):
                    continue
                name, encoding = tool.cli_parameters.get(parameter.name, (parameter.name, "value"))
                form = ", ".join(parameter.opts)
                formatter.write_text(f"{form}: {name or '$'} ({encoding})")
            formatter.write_text("\b\n" + json.dumps(tool.input_schema, ensure_ascii=False, indent=2))
        if tool.examples:
            with formatter.section("Examples"):
                for example in tool.examples:
                    formatter.write_text(json.dumps(example, ensure_ascii=False))


class OperationGroup(click.Group):
    """Keep parent help an overview and child help free of execution resources."""

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        """Select swarm details when the existing file option is present."""
        ctx.meta["swarm_help"] = any(
            argument == "--swarm-input" or argument.startswith("--swarm-input=")
            for argument in args
        )
        return super().parse_args(ctx, args)

    def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        """Show only selected swarm details; ordinary root help stays an overview."""
        super().format_help_text(ctx, formatter)
        if self.name == "delivery" and "swarm_input" in {p.name for p in self.params}:
            if ctx.meta.get("swarm_help"):
                OperationCommand(
                    "swarm", feature="swarm", params=self.params,
                ).format_help_text(ctx, formatter)
            else:
                formatter.write_paragraph()
                formatter.write_text(TOOLS["swarm"].description)
