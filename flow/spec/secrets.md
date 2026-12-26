# Secrets

Schema of the secret store: [`schema/secrets.schema.json`](schema/secrets.schema.json).

Flows need passwords, API tokens and keys. flow keeps them **encrypted at rest**, out of the
program, and out of every journal and log.

## 1. Decisions in one table

| Question | v0 decision |
|---|---|
| Where does a program refer to a secret? | only through a reference `{"$secret": {"id": "crm.password"}}` (§2) |
| Where do encrypted values live? | in the **binding**, in its secret store section, normally a separate file next to it (§3) |
| Who encrypts? | the target machine, as the user that will run the flows: `truestep secret set` (§6) |
| Cipher | AES-256-GCM, a random 96-bit nonce per value, associated data binds store, id, version, key id and the `for` restriction (§5) |
| Key | 256-bit random key per (machine, user), protected by the OS: Windows DPAPI `CurrentUser` with fixed entropy; Linux a file with mode 0600 in a 0700 directory, optionally a libsecret- or TPM-backed provider (§5). On Linux the file mode does **not** protect against a stolen disk or backup (§7) |
| Who decrypts? | the MCP server that receives the reference, at call time; the runner decrypts only to verify at load time and discards the plaintext (§4) |
| Rotation | `truestep secret set` again → a new version; old versions kept until `prune` (§6) |
| Missing key or value | load-time error `SecretUnavailable`; nothing runs (§5) |
| Journals and fingerprints | never plaintext, never ciphertext; the fingerprint contains the secret **id** only (§4) |

## 2. References in the program

```json
{ "kind": "call", "capability": "mail.send",
  "args": { "connection": "smtp-main", "to": { "var": "to" }, "subject": "Report" } }

{ "kind": "call", "capability": "pad.web.login",
  "args": { "user": "robot01", "password": { "$secret": { "id": "portal.password" } } } }
```

- A secret is a value of type `secret`. It can be stored in a variable, passed to a sub-flow and
  passed to a capability parameter typed `secret` (`x-flow-type: secret`). No operator or
  function accepts it (no concatenation, no `toString`, no comparison), so a program cannot leak
  it into a string, a log or a file.
- The program writes only `id`; the program schema **rejects** a `version`. The runner fills in
  the binding's current version (versions are per store and per machine, so a pinned version would
  make the program non-portable). The `version` appears only in the wire form of §4.2.
- Ids match `^[a-z0-9][a-z0-9._-]{0,127}$`. An id names **one credential for one destination**.
- Most credentials belong to a connection (catalog-and-binding.md §4) and do not appear in the
  program at all.
- Converters: a PAD "sensitive" literal (stored by PAD encrypted for the user who made the flow)
  is never decrypted by the converter. It becomes a reference with a generated id
  (`<flow>.<variable>`), and the conversion report says `truestep secret set <id>` is needed. A
  plaintext password in the source becomes a reference too, with a warning in the report.

## 3. Placement: in the binding, never in the program

The encrypted values are environment data and live with the binding:

```json
// binding
"secrets": { "store": "office-pc-07.secrets.json" }
```

The path of the store (and of every `catalogs[].path`) is resolved **relative to the directory of
the binding file**. A binding shared by several machines therefore works unchanged, with one store
per machine at the same relative path.

```json
// office-pc-07.secrets.json
{ "flowSecrets": "0.1",
  "storeId": "01JD4C2V6Y0M9X8W7V6T5S4R3Q",
  "keyRef": { "provider": "dpapi-user", "keyId": "01JD4C2V9N8B7V6C5X4Z3A2S1D" },
  "secrets": {
    "portal.password": {
      "description": "portal login of the robot account",
      "for": "capability:pad.web.login.password",
      "current": "2",
      "versions": {
        "1": { "createdAt": "2026-10-01T09:00:00Z", "keyId": "01JD4C2V9N8B7V6C5X4Z3A2S1D",
               "alg": "A256GCM", "nonce": "base64...", "ct": "base64..." },
        "2": { "createdAt": "2026-11-20T09:00:00Z", "keyId": "01JD4C2V9N8B7V6C5X4Z3A2S1D",
               "alg": "A256GCM", "nonce": "base64...", "ct": "base64..." } } } } }
```

Why the binding and not the program:

1. The program is meant to be shared, reviewed and committed, and to run unchanged in test and
   production. A secret is the most environment-specific thing there is.
2. The ciphertext is bound to a machine and a user (§5). The same program on three machines
   needs three different ciphertexts; in the program that would mean three programs.
3. Rotation would change the program, its hash, and therefore block the resume of a run that
   started before the rotation.

Why a **separate file** referenced by the binding (rather than inline in the binding file): the
binding of an environment (servers, pins, connections) is shared by every machine of that
environment and is worth keeping in version control; the secret store is per machine and user,
changes on every rotation, and should not be committed. The binding schema also allows the store
inline (`"secrets": {"inline": {...}}`) for single-machine setups. Either way it is part of the
binding, never of the program.

`for` (optional) restricts where a secret may be used: `connection:<name>` or
`capability:<id>.<param>`. Using it elsewhere is a load-time error, and, because a secret can
travel in an `any` variable, the runner also checks it **at run time**: when it encodes a `secret`
for a call it verifies the destination against `for`, and encodes a `secret` only into a parameter
typed `x-flow-type: secret` (anything else is `TypeMismatch`). `for` is part of the associated
data of the ciphertext (§5), so editing it in the store without the key makes the value fail to
decrypt; changing `for` means encrypting again (`truestep secret set`). This is the mechanical form of
the rule "a different destination is a different id": the fingerprint of a call contains the id
but not the version (so a rotation does not change it), and a store entry whose content was
swapped to another tenant under the same id would make a recorded result look valid for a
different destination. Re-targeting a credential therefore means a new id (and usually a new
connection name), never a new version.

## 4. Resolution at run time

1. **Load time**: the runner resolves every reference (program and connections) to
   `(id, current version)`, checks that the store has it, that its key is available, and that it
   decrypts (AEAD tag valid). It then discards the plaintext. Any failure:
   `SecretUnavailable` with the id and the reason (`NoSuchId`, `NoSuchVersion`, `KeyUnavailable`,
   `DecryptFailed`, `NotAllowedHere`); nothing runs. Passing a secret to a server whose binding
   entry lacks `secretStore: true` is `NotAllowedHere`, also at load time. `secretStore: true` is
   meaningless for an `http` server (the key is per machine and user) and the binding schema
   forbids it.
2. **Call time**: the runner sends `{"$secret": {"id": "...", "version": "2"}}` in the argument.
   The server, started by the runner with the store's location (`TRUESTEP_SECRET_STORE`, only for
   servers whose binding entry has `"secretStore": true`), decrypts it when it needs the value,
   holds it in an opaque type, and never writes it to its journal, its result, its evidence or its
   error messages. A plaintext value where a reference is required is `InvalidArgument`
   (BeforeEffect). If decryption fails at call time (the version was pruned, or the store was
   replaced during the run) the call fails with `SecretUnavailable` (BeforeEffect, halting).
3. **Fingerprint**: a `secret` argument enters the call fingerprint as `{"$secret": {"id": ...}}`
   — the id only. Same id, new version (a rotation between a crash and the resume) is the same
   call; a different id is a different call (`IdempotencyKeyReused` on reuse of a `callId`).
4. The run log records the id and version used, never the value.

## 5. Keys and encryption

**Key.** One 256-bit random secret-store key per (machine, user), with a `keyId` (ULID). It is
separate from the HMAC key used for call fingerprints (different purpose; rotating one must not
affect the other).

| OS | Location and protection |
|---|---|
| Windows | `%LOCALAPPDATA%\flow\keys\secret-keys.json`; each key value is a DPAPI blob (`CryptProtectData`, `CurrentUser` scope, **mandatory entropy**: the UTF-8 bytes of `truestep-secret-key/v1`, so that two implementations can read each other's key file), base64 |
| Linux | `keyRef.provider: "file-0600"`: `$XDG_STATE_HOME/truestep/keys/secret-keys.json` (default `~/.local/state`); file 0600, directory 0700, owned by the user. A key file readable by others is refused (`KeyUnavailable`). Optional providers `libsecret` (the desktop keyring, when an unlocked session exists) and `tpm2` (a key sealed by the TPM, bound to the user) keep the key out of the file system |
| macOS | not in v0 (Keychain planned) |

`file-0600` is the default on Linux because unattended runs often have no unlocked keyring
session. Keychain (macOS) may be added as another `keyRef.provider`.

Creating a key (first `truestep secret set`) takes an exclusive lock on the key file in addition to
the lock of the store file, and creates the key file exclusively, so that two stores that share one
`secret-keys.json` cannot race.

**Encryption of one value.**

```
alg   = AES-256-GCM (.NET System.Security.Cryptography.AesGcm; Python cryptography AESGCM)
nonce = 12 random bytes, fresh for every encryption
aad   = UTF-8 of  "truestep-secret/v1" 0x00 storeId 0x00 id 0x00 version 0x00 keyId 0x00 for
        (for = the secret's `for` field, or the empty string if it has none)
ct    = ciphertext || 16-byte tag      (stored base64 in "ct"; nonce base64 in "nonce")
plaintext = UTF-8 of the secret string
```

The associated data binds a ciphertext to its place and its destination: copying the ciphertext of
`portal.password` into `bank.password`, or from version 1 to version 2, or into another store, or
editing its `for` to point at another destination, fails authentication instead of silently
decrypting to the wrong credential. The test vector (`examples/secrets/aead-test-vector.json`)
includes the failing cases. The number of
encryptions per key is tiny, so random 96-bit nonces are safe.

**No key, no run.** If the key file is missing, the DPAPI blob cannot be unprotected (password
reset, profile moved, another user), or the permissions are wrong, every reference is
`SecretUnavailable(KeyUnavailable)` at load time. There is no fallback, no prompt during a run,
and no plaintext mode.

**No key distribution.** Keys never leave the machine and cannot be exported. Moving to a new
machine or user means entering the secrets again (`truestep secret set`). This is a deliberate
trade: nothing to steal in transit, nothing to back up.

## 6. Operations (CLI)

| Command | Effect |
|---|---|
| `truestep secret set <id> --store <file> [--for <target>]` | reads the value from a no-echo prompt or from stdin (never from the command line), encrypts it as a **new version**, makes it `current`. `--for` sets the `for` restriction (included in the associated data). Creates the key on first use |
| `flow secret list --store <file>` | ids, versions, dates, `for`; never values |
| `flow secret check --binding <file> [--program <file>]` | the load-time check of §4.1, without running |
| `flow secret prune <id> --keep <n>` | deletes old versions |
| `flow secret rekey --store <file>` | creates a new key and re-encrypts every value under it; the old key is deleted only by an explicit `--drop-old-key` |
| `flow secret rm <id>` | deletes the secret |

Writes are atomic (temporary file, flush, rename). Every command works on one store file under a
lock.

## 7. Threat model

Protected against: reading the store or the program from a copy, a backup, a repository, or
another user of the machine; on **Windows** also a stolen disk (without the user's Windows
credentials), because the key is a DPAPI blob; swapping
ciphertexts between ids, versions or stores; secrets leaking into programs, logs, journals,
results and fingerprints.

**Not** protected against, on Linux with `file-0600`: **a stolen disk or a backup**. A disk or a
backup that contains `~/.local/state` exposes both the key file and the store, and the file mode
(0600) does not help once the files are read from another system. Keep `truestep/keys` out of
backups and images, use full-disk encryption, or choose the `tpm2` provider. Also **not**
protected against: code running as the same user on the same machine (it can call DPAPI
or read the 0600 file, exactly as the runner does), an administrator, or a compromised server
that receives references and decrypts them. Restricting the store path to servers marked
`secretStore` reduces accidents, not attacks by same-user code. This is the same boundary as PAD's
own sensitive values and the Windows credential manager.

## 8. Alternatives considered

| Alternative | Why not (in v0) |
|---|---|
| Encrypted values in the program | the program is shared and environment-independent; ciphertexts are machine/user-bound; rotation would change the program hash and block resumes (§3) |
| Per-value DPAPI without an own key | Windows-only; no associated data, so ciphertexts can be swapped between ids; no uniform format to test with vectors on Linux |
| OS credential store only (Windows Credential Manager, libsecret) | no binding of value to id/version, size limits, keyring availability in unattended sessions; possible later as a key provider |
| Passphrase-derived key (Argon2) | needs a human at every run; unattended runs are the main use |
| Central vault (Azure Key Vault, HashiCorp Vault) | needs network and an identity for the robot; a later store provider (`store.kind`) |
| Asymmetric sealing (admin encrypts on their PC for the target machine's public key) | solves remote provisioning; adds key exchange and enrolment. Kept as an open question |
| XChaCha20-Poly1305 | not in the .NET base library; AES-GCM is, and is hardware-accelerated |
| Runner decrypts and sends plaintext to the server | plaintext would cross the MCP transport and appear in any transport log or proxy; with references only the server that needs the value sees it |
