# Provider responses

One body per endpoint the clients read, in the providers' wire format
(kie.ai: HTTP 200 with the outcome in `code`; Higgsfield: the SDK's JSON).

Origin: the shapes documented at docs.kie.ai / docs.higgsfield.ai and
verified against the live APIs when the clients were written (see
`src/ofmhelpers/aigenproviders/CLAUDE.md`), with ids and URLs replaced by
placeholders. They were NOT re-recorded during the testing overhaul: that
needs paid calls. `tests/contract/test_ai_provider_contract.py -m live`
checks the real APIs still answer this way.

`apiyi/` is recorded, not documented: `task_moderated.json` is the real
`GET /v1/tasks/{id}` answer of a Wan 3.0 task Alibaba's content check
refused (prod 2026-11-07, job 1881dd9b), ids and links replaced. The code
comes only inside the message, `[DataInspectionFailed] ...`.

`bouncy/` and `oopsie/` are recorded, not documented: the real read-only GET
answers of 2026-11-29 (`reports/research/bouncy-wire/real-answers.json`,
`reports/research/oopsie-wire-real-answers.json`), slugs, destinations and ids
replaced, one link or two pages kept. `bouncy/created.json` and `updated.json`
are the real `POST /links` and `PUT /links/{id}` answers of a throwaway link
(made and deleted 2026-11-29, `reports/research/bouncy-wire/real-write-answers.json`):
a created link's `createdAt` is ISO 8601 and it has no `updatedAt`, unlike a listed one.
