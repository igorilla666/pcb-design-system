# Regression fixtures

Each fixture reproduces a real failure mode. Add a fixture and a focused test
whenever a new failure is found; do not replace it with a chat-only lesson.

- `pcb/root-uuid.kicad_pcb` reproduces an invalid root-level KiCad PCB UUID.
- `electrical-freeze/run003-defects.json` maps the blocking defects from the
  independent PIC-programmer audits to their executable regression tests.
- `electrical-freeze/manufacturer-guidance-defects.json` preserves the false-PASS
  path where component limits existed but official implementation advice and
  project deviations were not mechanically reviewed.
- `electrical-freeze/reference-design-user-choice-defects.json` prevents silent
  LLM topology invention when no official reference design was found and rejects
  unapproved custom designs or user-supplied documents outside controlled sources.
