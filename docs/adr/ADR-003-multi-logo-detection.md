# ADR-003 — Logo instance as processing unit
Status: proposed for integrator ratification; multi-logo capability is a user requirement.
Context: one document can contain multiple brands, each with disconnected components.
Decision: document → page → logo instances → assets/reports; detect unknown count via spatial analysis first, group symbols and lettering, use local routing and independent errors. Allow explicit review when ambiguous.
Alternatives: one file = one SVG (cannot meet user requirement); each component = logo (splits typography); mandatory ML detector (unvalidated cost and coverage).
Consequences: grouping correctness is a first-class gate; stable instance IDs, masks/coordinates, UI correction later. Validate synthetic varied counts/layouts and private tennis case.
