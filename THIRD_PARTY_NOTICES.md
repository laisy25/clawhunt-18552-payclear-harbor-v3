# Third-party notices

This package includes the following third-party components. The complete wheel
SHA-256 inventory is `docs/third_party_wheels.json` and
`docs/third_party/SHA256SUMS`; each package's extracted license text is under
`docs/third_party/<name>-<version>/`.

| Component | Version | Declared license | License text |
|---|---:|---|---|
| tieout | 0.1.0 (commit `d0d9d9b2`) | Apache-2.0 | `environment/app/LICENSE` |
| annotated-types | 0.8.0 | MIT | `docs/third_party/annotated-types-0.8.0/` |
| click | 8.5.1 | BSD-3-Clause | `docs/third_party/click-8.5.1/` |
| defusedxml | 0.7.1 | PSFL (Python Software Foundation License) | `docs/third_party/defusedxml-0.7.1/` |
| hypothesis | 6.179.0 | MPL-2.0 | `docs/third_party/hypothesis-6.179.0/` |
| iniconfig | 2.3.1 | MIT | `docs/third_party/iniconfig-2.3.1/` |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | `docs/third_party/packaging-26.4/` |
| pluggy | 1.7.0 | MIT | `docs/third_party/pluggy-1.7.0/` |
| pydantic | 2.14.4 | MIT | `docs/third_party/pydantic-2.14.4/` |
| pydantic_core | 2.50.5 | MIT | `docs/third_party/pydantic_core-2.50.5/` |
| Pygments | 2.21.1 | BSD-2-Clause | `docs/third_party/Pygments-2.21.1/` |
| pytest | 9.2.0 | MIT | `docs/third_party/pytest-9.2.0/` |
| PyYAML | 6.0.5 | MIT | `docs/third_party/PyYAML-6.0.5/` |
| sortedcontainers | 2.4.0 | Apache-2.0 | `docs/third_party/sortedcontainers-2.4.0/` |
| typing_extensions | 4.16.0 | PSF-2.0 | `docs/third_party/typing_extensions-4.16.0/` |
| typing-inspection | 0.4.5 | MIT | `docs/third_party/typing-inspection-0.4.5/` |

## Base image

The environment Dockerfile pins
`python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2`.
The official Python image is not redistributed in the lightweight source package.
If the buyer or evaluator builds completely offline, preload the same digest or
provide the image from its own registry mirror. If the optional OCI tar is
attached, its license and source notice travel with that tar.

## Tieout and Mojaloop

tieout is licensed under Apache-2.0; its copyright and license are retained in
`environment/app/` and its source is public. Mojaloop central-settlement is
Apache-2.0 and was consulted as a public behavioral reference only; no Mojaloop
code is included. The original task material is licensed under Apache-2.0; see
`NOTICE` and `docs/SOURCES.md`.

## Notes

The presence of a wheel or license file is not a claim that the package is
endorsed by the third party. The wheels are unmodified upstream artifacts for the
declared versions. `hypothesis` is a test-only dependency; the task's runtime
logic does not import it.
