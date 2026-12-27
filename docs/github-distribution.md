# Static distribution for ABI 5

## Official device channel

Firmware 5.0.0 and Store 0.3.11 use [aster-source-v5.json](https://aster-releases.obs.cn-south-1.myhuaweicloud.com/aster-source-v5.json) on Huawei OBS. The previous channel and historical GitHub mirror serve earlier clients. Keep ABI 4 devices on their existing source. An ABI 4 package must be rebuilt from source before it can run on ABI 5.

The public descriptor contains a `base_url` for one immutable release. That release contains `aster-source.json`, board-specific setup plans, catalogs, manifests, icons, and content-addressed blobs. The setup plan uses the device's runtime board ID and CPU target. For the official channel, `market_url` points to `aster-source-v5.json`. Changing the older root would also affect device setup.

The [ABI 5 publication list](https://github.com/hello-myj/aster-releases/blob/main/publication-abi5.json) selects applications. Follow the [OBS publication guide](https://github.com/hello-myj/aster-releases/blob/main/docs/obs-distribution.md) to verify inputs and notices, check version transitions, stage a snapshot and activate the channel. Keep credentials outside the repositories. The SDK's `distribute publish` command only publishes GitHub Releases.

## Export locally

Start with [setup profiles](setup-server.md) and app catalog releases generated for the same ABI. Use a new output directory. The example reads three profiles and writes files locally. Run it from an activated SDK shell.

```sh
aster distribute export --setup-data SETUP_DATA --store-data STORE_DATA \
  --board osptek-p4-st7102 --board aster.esp32s3.lckfb --board fakepod-s31 \
  --origin https://aster-releases.obs.cn-south-1.myhuaweicloud.com \
  --repository hello-myj/aster-releases --tag public-example --output build/public-example
```

The exporter checks hardware identity, AOT packages, metadata limits, resource paths and file digests. Identical blobs can be shared across boards. It only selects the ABI 5 entry name for the official OBS origin. Other HTTPS roots use `aster-source.json`. A custom origin must have a hostname without a path, credentials, port, query or fragment.

## Separate GitHub channel

If you operate your own GitHub distribution, use a separate repository and omit `--origin` during export. The descriptor then refers to a pinned GitHub download URL. Use the same repository, tag and directory when publishing. The second command below makes the release public and changes that repository's latest release.

```sh
aster distribute export --setup-data SETUP_DATA --store-data STORE_DATA \
  --board aster.esp32s3.lckfb --repository OWNER/REPO \
  --tag abi5-example --output build/abi5-example
aster distribute publish --repository OWNER/REPO \
  --tag abi5-example --output build/abi5-example
```

Use an authorized `gh` login. The publisher validates the export, creates a draft, uploads each file and marks the release as latest. It refuses an existing tag. The channel URL is `https://github.com/OWNER/REPO/releases/latest/download/aster-source.json`. The exporter limits GitHub releases to 1,000 assets. Verify the device can fetch the descriptor, follow HTTPS redirects, and resume downloads with Range on its actual network.

## Device maintenance

- For an empty FAT32 card, follow the on-screen resource setup or use the matching [firmware 5.0.0 offline SD archive](https://github.com/hello-myj/aster-firmware/releases/tag/firmware-v5.0.0). Do not unpack an empty-card archive over existing user files.
- A healthy installation may skip setup. Updating firmware alone can leave an older Store installed. An earlier ABI 5 Store may browse a custom catalog while still checking its own updates on the older channel. Install Store 0.3.11 for the correct CPU over serial or follow the [resource repair instructions](https://github.com/hello-myj/aster-releases/blob/main/docs/obs-distribution.md#device-setup-and-upgrades) with all applications stopped.
- Store 0.3.11 recognizes the exact previous factory URL and keeps custom catalog URLs. Its own update checks use the built-in ABI 5 channel. Resource setup also records the setup plan's `market_url`. Check that value before running setup for a custom deployment.

Network installation requires working DNS, HTTPS, device time and a compatible trust store. Verify the full payload against its published SHA256. See [HTTP behavior](http.md) for the client limits.
