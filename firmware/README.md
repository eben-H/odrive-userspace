# GatewayV2 firmware: ODrive S1 torque bridge

`GatewayV2-ODrive-S1-bridge-v1.0.0-DEV-960fed36.zip` is the compiled firmware, packed for RetroPilot's web flasher. It holds the application (`odrive_steer.bin.signed`), the bootstub (`bootstub.bin`), a manifest and a short README. No source code.

- Version text the running firmware reports over USB: `v1.0.0-DEV-960fed36-DEBUG`
- Target: RetroPilot GatewayV2. **Do not flash it to the ODrive.**
- A development build, signed with the development key.

Check the download before flashing:

```
cd firmware && sha256sum -c SHA256SUMS.txt --ignore-missing
```

The application and the bootstub inside the ZIP are byte for byte the files that were on the gateway in every test described in `docs/TEST-SUMMARY.md`; their checksums are in `SHA256SUMS.txt` too.

How to flash and how to confirm the version: see "Flash the GatewayV2" in the top-level `README.md`.
