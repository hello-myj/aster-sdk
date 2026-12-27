# Hello Aster

```text
aster build
aster run --port <串口>
```

在生成的工程里修改 `src/main.c` 和 `app.toml`。创建时所选架构保存在 `[sdk].target`；生成的包要求 ABI 5.0。设备的 CPU、AOT 配置、所需能力和板型限制匹配时可复用同一安装包。产物在本目录的 `build/` 和 `dist/`。
