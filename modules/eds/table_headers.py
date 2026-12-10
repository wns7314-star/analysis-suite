"""Column roles from table header names (used by parse_table for pasted and CSV tables)."""
import re


def role_of(header):
    """Column role from its header text: element / mass / norm_mass / norm_atomic / skip / None (not known)."""
    h = header.casefold().replace(" ", "")
    if not h:
        return None
    if re.search(r"sigma|error|err\.|σ|±|ratio|apparent|series|line|cps|count|intensity|netto|^net|k-?ratio", h):
        return "skip"
    # atomic number column: At. No., AN, Z, Ordnungszahl
    if re.search(r"^at\.?no\.?|atomicno|^an\.?$|^z$|^no\.?$|ordnungs", h):
        return "skip"
    if re.search(r"^el(e|i|é)m|^eiem|^elm|element|^el\.?$|원소|^elt\.?$", h):
        return "element"
    if re.search(r"atom|at\.?%|at\.\]|\[at|^at$|원자", h):
        return "norm_atomic"
    if "norm" in h or "정규" in h:
        return "norm_mass"
    if re.search(r"unn|mass|wt|weight|conc|질량|함량", h):
        return "mass"
    return None
