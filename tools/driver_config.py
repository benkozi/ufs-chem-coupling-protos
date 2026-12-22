"""The driver template of a component list (the weather model's ufs.configure.*.IN shape) and the field dictionary."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import Field, model_validator

from tools import ladder as ld
from tools import manifest as mf
from tools.catchem_yaml import standard_name
from tools.manifest import Strict


class FieldDictionaryEntry(Strict):
    standard_name: str = Field(description="NUOPC standard name.")
    canonical_units: str = Field(
        description="Canonical units (required on every entry, aliased ones included)."
    )
    alias: str | None = Field(
        default=None, description="An alias the UFS-pinned CATChem needs, or omitted."
    )


class FieldDictionary(Strict):
    version_number: float = Field(description="Dictionary version.")
    institution: str = Field(description="Dictionary institution.")
    description: str = Field(description="Dictionary description.")
    entries: list[FieldDictionaryEntry] = Field(
        description="The entries, in file order."
    )


class FieldDictionaryFile(Strict):
    field_dictionary: FieldDictionary = Field(
        description="The file's single top-level key."
    )

    def to_text(self) -> str:
        """The file's text, as to_yaml writes it."""
        return yaml.safe_dump(
            self.model_dump(mode="json", exclude_none=True), sort_keys=False
        )

    def to_yaml(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_text())


def load_field_dictionary(path: Path) -> FieldDictionaryFile:
    return FieldDictionaryFile.model_validate(yaml.safe_load(path.read_text()))


class FieldDictionaryFragment(Strict):
    """The emission entries alone, for appending to a host's dictionary (the weather model's fd_ufs.yaml)."""

    entries: list[FieldDictionaryEntry] = Field(
        description="The emission entries, in manifest order."
    )

    def to_yaml(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(
                {"field_dictionary": self.model_dump(mode="json", exclude_none=True)},
                sort_keys=False,
            )
        )


def emission_fragment(
    manifest: mf.Manifest, without: frozenset[tuple[str, str]] = frozenset()
) -> FieldDictionaryFragment:
    """The manifest's emission entries, less the (category, variable) pairs a rung's CECE selection leaves out."""
    return FieldDictionaryFragment(
        entries=[
            FieldDictionaryEntry(
                standard_name=standard_name(category, variable),
                canonical_units=spec.units,
            )
            for category, cat in manifest.categories.items()
            if not cat.is_point_table
            for variable, spec in cat.variables.items()
            if (category, variable) not in without
        ]
    )


WM_KEY_WIDTH = 32


def render_wm_driver(driver: ld.DriverSpec) -> str:
    """The weather model's tests/parm/ufs.configure.atmaero.IN, line for line, with the given components and sequence.

    Without the time loop and with `Diagnostic = 0` for ATM it is the weather model's ufs.configure.atm.IN.

    A component's placeholders are its label in lower case (`@[atm_model]`, `@[chm_petlist_bounds]`), as in the
    weather model's file.
    """
    lines = [
        "#############################################",
        "####  UFS Run-Time Configuration File  ######",
        "#############################################",
        "",
        "# ESMF #",
        "logKindFlag:            @[esmf_logkind]",
        "globalResourceControl:  @[ESMF_THREADING]",
        "",
        "# EARTH #",
        f"EARTH_component_list: {' '.join(driver.components)}",
        "EARTH_attributes::",
        "  Verbosity = 0",
        "::",
        "",
    ]
    for label in driver.components:
        lines += [
            f"# {label} #",
            *[
                f"{label}_{key}:".ljust(WM_KEY_WIDTH) + f"@[{label.lower()}_{key}]"
                for key in ("model", "petlist_bounds", "omp_num_threads")
            ],
            f"{label}_attributes::",
            "  Verbosity = 0",
            *[f"  {line}" for line in driver.component_attributes.get(label, [])],
            "::",
            "",
        ]
    lines += ["# Run Sequence #", "runSeq::"]
    if driver.time_loop:
        lines += [
            "  @@[coupling_interval_sec]",
            *[f"    {line}" for line in driver.run_sequence],
            "  @",
        ]
    else:
        lines += [f"  {line}" for line in driver.run_sequence]
    lines.append("::")
    return "\n".join(lines) + "\n"


class HostedImportRow(Strict):
    standard_name: str = Field(description="Standard name of the hosted CECE export.")
    category: str = Field(description="Category of the totals record.")
    variable: str = Field(description="Variable of the totals record.")
    file: Path = Field(
        description="Absolute path of the inventory the export is regridded from."
    )

    @model_validator(mode="after")
    def _single_tokens(self) -> HostedImportRow:
        # the driver splits a row on whitespace (NUOPC_FreeFormat)
        for name in ("standard_name", "category", "variable", "file"):
            value = str(getattr(self, name))
            if not value or any(c.isspace() for c in value):
                raise ValueError(
                    f"{name} {value!r} must be non-empty and free of whitespace"
                )
        return self

    def render(self) -> str:
        return f"{self.standard_name} {self.category} {self.variable} {self.file}"
