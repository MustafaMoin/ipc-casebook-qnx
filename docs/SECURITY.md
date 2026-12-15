# Security and capture handling

IPC Casebook is designed for a private local workstation. The service binds to loopback. Its API checks the active Host and browser origin and requires an in-memory session token for case requests. Keep it behind the local workstation's access boundary. It supplies no multi-user authentication or authorization.

JSON and evidence ZIPs are untrusted inputs. The importer bounds input, nesting, archive members and expanded size. It rejects unexpected paths, links, encrypted members, unsupported compression and invalid hashes. It reads members in memory and recomputes analyses from original captures and saved policies. The browser renders capture strings as text and generated HTML reports escape source data.

An evidence export can contain original response bodies, telemetry values, process names, paths and exact event timestamps. Review copies before publication. Preserve raw originals privately, and label any redacted dataset as a separate capture. SHA-256 detects changes to bytes. The provenance in a capture remains a claim from its source.

Keep the work directory on local storage you control. Case data and exported bundles use the host's filesystem access controls. Retain backups if the original capture cannot be collected again. The QNX SDK, machine images, account credentials and licenses are obtained through QNX and kept outside the application and release tree.

The API and storage regression tests cover loopback boundaries, malformed input, hashes, rendering, replay and process concurrency. See [Release status](RELEASE_STATUS.md) for the executed evidence and [Architecture](ARCHITECTURE.md) for data flow.
