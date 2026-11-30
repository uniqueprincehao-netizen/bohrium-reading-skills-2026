"""Shared case-contract, measurement and verification helpers."""
import hashlib
import re

MEASUREMENT = re.compile(
    r"(?<![A-Za-z0-9_.])([+−-]?\d+(?:\.\d+)?(?:\s*[×x]\s*10\^?-?\d+)?)"
    r"[ \t]*(%|‰|μs|µs|us|ms|ns|min|sec|hr|h|s|km|kg|kWh|GB|MB|°C|dB|m|t)(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_.])([+−-]?\d+\.\d+)(?![A-Za-z0-9_])"
)


def quantities(text):
    for match in MEASUREMENT.finditer(text):
        value = (match[1] or match[3]).replace("−", "-").replace("×", "x").replace(" ", "")
        unit = (match[2] or "").replace("µ", "μ")
        yield match, value + unit


def contract_names(contract):
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return list(dict.fromkeys([*contract["properties"], *contract.get("required", [])]))
        for key in ("fields", "required_fields", "required"):
            if isinstance(contract.get(key), list):
                return contract_names(contract[key])
        return list(contract)
    result = []
    for item in contract if isinstance(contract, list) else []:
        name = item.get("name") or item.get("field") or item.get("key") if isinstance(item, dict) else item
        if isinstance(name, str):
            result.append(name)
    return list(dict.fromkeys(result))


def verification_signature(work, draft):
    digest = hashlib.sha256(draft.encode("utf-8"))
    for name in ("evidence_ledger.json", "citation_ledger.json", "comparison_matrix.md",
                 "gap_derivation.json", "contribution_binding.json", "allowed_numbers.json"):
        file = work / name
        digest.update(name.encode())
        if file.is_file():
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()
