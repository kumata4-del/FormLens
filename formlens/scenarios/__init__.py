"""Synthetic scenario plug-ins (tests / demos).

Every module in this package defines ``register(S: dict) -> None`` and adds
``formlens.synthetic.Scenario`` objects to ``S`` (scenario key -> Scenario).
The scenario whose key equals an exercise key is that exercise's primary
scenario (demo, HUD tests); additional keys (e.g. ``deadlift_sumo`` with
``exercise="deadlift"``) cover variants and extra faults.
"""
