# Rule sources

Every rule and Vastu finding cites one of these sources. Each entry records where the copy came from, the SHA-256 of the file that was read, and what we may do with it. Page numbers in citations refer to these exact files.

| Source | Used by |
|---|---|
| DCPR 2034 (Greater Mumbai) | `agents/compliance/rules/dcpr_2034.json`, `rag/sources.json` |
| Complete Vastu Guide (Vastu Sastra) | `agents/compliance/rules/vastu_complete_guide.json`, `rag/sources.json` |
| MCGM Unified Schedule of Rates 2018 (Building) | `agents/cost/rates/mumbai_mcgm_usor_2018.json` (rate benchmarks, not RAG) |

`rag/sources.json` holds the same URL and SHA-256 for the RAG build, which downloads each file into the git-ignored `rag/cache/` and refuses a file whose checksum differs (see `rag/README.md`).

## DCPR 2034 (Greater Mumbai)

- **Title:** Development Control and Promotion Regulations for Greater Mumbai 2034 (Greater Mumbai Development Plan 2034).
- **Issued by:** Urban Development Department, Government of Maharashtra, notification No. TPB. 4317/629/CR-118/2017/DP/UD-11, dated 8 May 2018, published in the Maharashtra Government Gazette.
- **Copy read:** the copy published by the Municipal Corporation of Greater Mumbai, 406 pages, file dated 10 Aug 2020. <https://portal.mcgm.gov.in/irj/go/km/docs/documents/MCGM%20Department%20List/Chief%20Engineer%20(Development%20Plan)/Docs/SANCTIONED%20DP2034/DCPR/DCPR%202034.pdf>
- **Retrieved:** 2026-12-12. SHA-256 `b417e528b717c76f26a1e4ad9acfebb503e5e3069a8ce4456abccc7b10b15d43`.
- **Pages:** the numbers printed at the foot of each page (PDF page = printed page + 43).
- **Currency:** amendments notified after this copy are not included. Check them before a finding is relied on.
- **Licence:** a government notification published in the Official Gazette. Section 52(1)(q) of India's Copyright Act, 1957 is understood to allow reproducing matter published in an Official Gazette. **Not yet verified:** India Code (indiacode.nic.in) refused requests on 2026-12-12. Until it is checked, we keep only short quotes for citation and do not commit the PDF.

## Complete Vastu Guide (Vastu Sastra)

- **Title:** Complete Vastu Guide: Vastu Sastra (Shastra). 12 pages, no author named.
- **Copy read:** PDF on the Jain University website, created 29 Oct 2018. <https://jainuniversity.org/wp-content/uploads/2018/10/Complete-Vastu-Guide.pdf>
- **Retrieved:** 2026-12-12. SHA-256 `ca7fcd62f9740932f7a24692d2fdb064862f16011650fc44f3d13b7ac24a2bec`.
- **Pages:** PDF page numbers (the document prints none).
- **Licence:** none stated, and the author is not named. We may cite it with short quotes. We must not redistribute it: do not commit the PDF or upload it to a shared bucket. A RAG index has to fetch it from the URL above, or use a source with a clear licence.
- **Status:** traditional advice, not law. Findings from it are never blocking.

## MCGM Unified Schedule of Rates 2018 (Building)

- **Title:** Unified Schedule of Rates for Common and Building Construction Works 2018, Volume I. Municipal Corporation of Greater Mumbai, City Engineer's and Chief Engineer's Department (BM). 303 pages.
- **Copy read:** PDF on the MCGM portal. <https://portal.mcgm.gov.in/irj/go/km/docs/documents/Unified%20Schedule%20of%20Rates/City%20Engineering/SOR%20Bldg%2001-05-2018%20GST-compressed.pdf>
- **Retrieved:** 2026-12-16. SHA-256 `e3a28df9ed6b2cf2af4332fe4ccf1c20b1bf36d5299261f59df491eaba3058cc`.
- **Pages:** the numbers printed at the foot of each page (for example item R2-CS-MW-3-c is on printed page 27, PDF page 44).
- **Currency:** operative from 1 May 2018 (general note 1). No newer building schedule was found on the MCGM portal on 2026-12-16. The rates are 2018 prices and are not escalated (see `agents/cost/rates.py`).
- **Terms:** rates include transport, duties and taxes, but exclude Works Contract Tax and Labour Cess (general note 6). They are for estimation (general note 14).
- **Licence:** a public document from a municipal body; no licence is stated. We use 13 item rates with their item codes as facts for comparison, and do not commit or redistribute the PDF.

## Still to find (S0.2)

- A second public Vastu guide with a stated licence.
- A cost index (for example from CPWD) to bring the 2018 schedule rates to current prices, and a schedule for a second city.
- Confirm the Copyright Act wording above on India Code, and check DCPR 2034 amendments after 2020 (e.g. via the Urban Development Department notifications).
