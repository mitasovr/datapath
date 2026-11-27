---
name: author-pdf-extraction-format
description: Create or repair standalone YAML rules for extracting structured records from a repeatable native-text PDF layout with the datapath-extract CLI.
---

# Author a PDF extraction format

Use this workflow when the desired output is a reusable PDF-to-records rule set.
For an upload into a resource, Form API already provides the PDF layout under
the original field. Use [configure-file-source](../configure-file-source/SKILL.md)
to describe that payload in a resource schema.

## Develop against a representative sample

1. Run `datapath-extract inspect sample.pdf`. Inspect the text observations,
   page positions and geometry used to recognize headers and align cells.
   Check that the required text is present in the native layout.
2. Describe the expected records, including missing values, repeated headers
   and multi-page rows when applicable. Write the format YAML and its output
   JSON Schema. Consult the [tested format examples](../../../runtime/rust/datapath-extract/tests/fixtures)
   for supported declarations.
3. Run `datapath-extract validate format.yaml schema.json`, then
   `datapath-extract extract format.yaml schema.json sample.pdf`. Inspect the
   resulting records and status. Validation alone checks the declarations;
   extraction shows what the rules actually select from this document.
4. Use `datapath-extract explain format.yaml schema.json sample.pdf` to inspect
   diagnostics, quality and trace. For geometry issues, use
   `datapath-extract render-debug sample.pdf overlay.svg`.
5. Compare the expected records with the same projection of the actual output
   using `datapath-extract compare actual.json expected.json`. Exercise the
   rules on representative variations. Keep shared fixtures synthetic or
   redacted while preserving the geometry and headers needed for the test.

Deliver the YAML, schema and reproducible sample checks. Document any fields or
page variants the rules could not extract reliably.
