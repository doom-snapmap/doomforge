"""Source-agnostic Tier 1 offline fidelity auditor for emitted DOOM 2016 enemy mods."""

from .mod_gate import AuditReport, audit_mod

__all__ = ["AuditReport", "audit_mod"]
