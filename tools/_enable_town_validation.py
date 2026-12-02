"""Re-enable towns.py's import-time validation (used while redesigning town grids)."""
src = open("towns.py").read()
src = src.replace("""else:
    pass  # [town-redesign] validation temporarily off; re-enabled by tools/_enable_town_validation.py""",
"""else:
    for _t in TOWNS:
        validate_town(_t)""")
open("towns.py", "w").write(src)
print("town validation re-enabled")
