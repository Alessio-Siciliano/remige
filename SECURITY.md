# Security

## Supported versions

Remige is in alpha: security fixes are released only for the latest published version.

| Version | Supported |
|---|---|
| latest published on PyPI | ✅ |
| older | ❌ |

## Reporting a vulnerability

**Don't open a public issue**: anyone could exploit the problem before it is fixed.

Use GitHub's private reporting instead:
[**Security → Report a vulnerability**](https://github.com/Alessio-Siciliano/remige/security/advisories/new).
The report is visible only to you and the maintainers.

If you can, include:

- the Remige and Python versions;
- the module involved (e.g. `remige.modules.storage`);
- the steps or a small script to reproduce the problem;
- the impact you expect (reading files, running code, ...).

You will get a first reply within 7 days. Once the fix is published, the vulnerability is
made public in a GitHub advisory, with your name if you wish.

## Verifying a package

Since version 0.1.0a7, wheel and sdist have a **provenance attestation** signed with
Sigstore: it proves that the file was built by this repository's release workflow, from a
specific commit, and not modified afterwards. The files are the same on PyPI and on the
GitHub release, so the check applies to both:

```bash
pip download remige==0.1.0a7 --no-deps -d packages/
gh attestation verify packages/remige-0.1.0a7-py3-none-any.whl --repo Alessio-Siciliano/remige
```

Or with the `remige-<version>.sigstore.json` file attached to the release, instead of the
attestation stored on GitHub:

```bash
gh attestation verify remige-0.1.0a7-py3-none-any.whl --repo Alessio-Siciliano/remige \
    --bundle remige-0.1.0a7.sigstore.json
```

On PyPI the attestations are also on each file's page ("Provenance").

## Scope

The protections of the bundled modules are especially important:

- `remige.modules.storage`: paths that escape the storage folder
  (`../`, absolute paths, symbolic links);
- `remige.modules.archive`: *zip slip* and *zip bomb* in `ZipArchiver.extract()`;
- `remige.modules.mail`: encryption of the SMTP connection (STARTTLS, on by default),
  which protects the credentials;
- scope isolation: data from one request visible to another request.
