# Third-party components

This repository contains none of these files. `install.sh` downloads them from their publishers, at fixed versions, after you agree to each licence. Addresses and checksums are in [components.toml](components.toml).

**Cleared** means a person checked the licence for this use. Decisions were recorded in a licence report dated 2026-12-16, except for the offline Wikipedia and llama.cpp for Vulkan, which a maintainer cleared on 2026-12-17, Parakeet, which Ben cleared on 2026-12-18, and the map, which a maintainer cleared on 2026-12-19. That is a careful reading, not legal advice. The `cleared` value in `components.toml` is what the installer shows.

## Linux builds

ARM64 is not supported yet. These builds await review and have not been tested on a device.

The program and wheel versions below are the same on both CPUs. The existing clearance decisions for the five native archives cover x86-64. The installer shows the ARM64 build review for each exact SHA-256. The pinned URLs, byte counts, digests and review fields are in the `build.aarch64` tables in [components.toml](components.toml). Review a changed digest separately.

| Component and use | ARM64 download | Licence | Review status | Reviewer | Date |
|---|---|---|---|---|---|
| `llama-cpp` | [b13361 Ubuntu ARM64 CPU archive](https://github.com/ggml-org/llama.cpp/releases/tag/b13361) | MIT | Pending | | |
| `llama-vulkan` | [b13361 Ubuntu ARM64 Vulkan archive](https://github.com/ggml-org/llama.cpp/releases/tag/b13361) | MIT | Pending | | |
| `colibri` | [v2.4.0 Linux aarch64, CPU only](https://github.com/JustVugg/colibri/releases/tag/v2.4.0) | Apache-2.0 and accompanying notices | Pending | | |
| `espeak-ng` | [espeakng-loader 0.2.4 manylinux 2.28 aarch64](https://pypi.org/project/espeakng-loader/0.2.4/#files) | GPL-3.0 for the library and data | Pending | | |
| `libzim`, local installation | [libzim 4.1.0 cp311-abi3 manylinux aarch64](https://pypi.org/project/libzim/4.1.0/#files) | GPL-3.0-or-later and bundled libraries listed below | Pending | | |
| `libzim`, hosted test use | Same pinned ARM64 wheel | Same wheel and bundled libraries | Pending | | |

Hosted Debian tests run on x86-64. Debian test setup requires the separate hosted-use decision before fetching the ARM64 wheel. Local strict ARM64 tests can use a verified copy of the wheel's extracted files at `/opt/orbitpat-test/libzim`.

The speech environment uses the existing hashed NumPy, sherpa-onnx and sherpa-onnx-core wheels. Hermes selects its own Linux ARM64 tools from the [upstream lock](https://github.com/NousResearch/hermes-agent/blob/3158e0779add50282a6fa69e16e4eb2a26a9a623/pm/lock.json). The model, voice, map and Wikipedia data files are identical on both architectures.

## Programs

For llama.cpp, llama.cpp for Vulkan, Colibri, eSpeak NG and libzim, “Cleared” in the general tables records the x86-64 decision. See the Linux builds table for each local ARM64 artifact and the separate hosted libzim use. An ARM64 approval record identifies the exact SHA-256 and use and includes a reviewer and calendar date.

| Component | Used for | Version | Licence | Credit | Status |
|---|---|---|---|---|---|
| [Hermes Agent](https://github.com/NousResearch/hermes-agent) `hermes-agent` | The agent | commit `3158e07` | [MIT](https://github.com/NousResearch/hermes-agent/blob/3158e0779add50282a6fa69e16e4eb2a26a9a623/LICENSE) | Copyright (c) 2025 Nous Research | Cleared |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) `llama-cpp` | Runs the models | b13361 | [MIT](https://github.com/ggml-org/llama.cpp/blob/b13361/LICENSE) | Copyright (c) 2023-2026 The ggml authors | Cleared |
| [llama.cpp for Vulkan](https://github.com/ggml-org/llama.cpp) `llama-vulkan` | Runs the models on the graphics chip | b13361 | [MIT](https://github.com/ggml-org/llama.cpp/blob/b13361/LICENSE) | Copyright (c) 2023-2026 The ggml authors | Cleared |
| [Colibri](https://github.com/JustVugg/colibri) `colibri` | Fallback for the ask-once models | v2.4.0, commit `3f367b9` | [Apache-2.0](https://github.com/JustVugg/colibri/blob/3f367b9bd0b426db1856948c0df94219e1b1a0b7/LICENSE) | Copyright 2026 Vincenzo Fornaro | Cleared |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) `speech-packages` | Runs the speech models | 2.0.4 | [Apache-2.0](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.4/LICENSE) | The k2-fsa project | Cleared |
| [NumPy](https://numpy.org) `speech-packages` | Arithmetic for the speech models | 2.5.5 (2.4.6 on Python 3.11) | [BSD-3-Clause](https://github.com/numpy/numpy/blob/v2.5.5/LICENSE.txt) | Copyright (c) 2005-2025, NumPy Developers | Read at the source, not part of the report |
| [espeak-ng](https://github.com/espeak-ng/espeak-ng) and espeak-ng-data `espeak-ng` | Text to phonemes | 1.52.0 | [GPL-3.0](https://github.com/espeak-ng/espeak-ng/blob/1.52.0/COPYING) | Jonathan Duddington, Reece H. Dunn and contributors | Cleared |

- **Hermes Agent** is installed by its own installer, which downloads uv, Python, Node.js, FFmpeg and many packages under their own licences. Its licence file adds that the MIT terms do not cover Nous Research's Google OAuth client. Orbitpat does not use it.
- **llama.cpp for Vulkan** is the same project, version and licence as llama.cpp. Its licence is kept in its folder after installation.
- **Colibri's** LICENSE, NOTICE and THIRD_PARTY_NOTICES.md are kept in its folder after installation.
- **espeak-ng** (GPL-3.0) is a separate component. The installer downloads its library and its data after you agree to the licence. Neither is part of this repository, and Orbitpat itself stays under the MIT licence. The build comes from the [espeakng-loader](https://github.com/thewh1teagle/espeakng-loader) package 0.2.4, and its source is at [espeak-ng 1.52.0](https://github.com/espeak-ng/espeak-ng/tree/1.52.0). Orbitpat loads it in a separate process that only produces speech. The licence text is stored next to it.
- The **Piper** program (GPL-3.0) is not used. sherpa-onnx runs the Piper voices.

## Language models

| Component | Used for | Version | Licence | Credit | Status |
|---|---|---|---|---|---|
| [Qwen3.5 0.8B](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF) `qwen-quick` | Quick | `6ab4614` | [Apache-2.0](https://huggingface.co/Qwen/Qwen3.5-0.8B/blob/main/LICENSE) | Qwen team, Alibaba Cloud. GGUF by Unsloth | Cleared |
| [Qwen3.5 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) `qwen-everyday` | Everyday | `e87f176` | [Apache-2.0](https://huggingface.co/Qwen/Qwen3.5-4B/blob/main/LICENSE) | Qwen team, Alibaba Cloud. GGUF by Unsloth | Cleared |
| [Qwen3.5 9B](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF) `qwen-deep` | Deep | `3885219` | [Apache-2.0](https://huggingface.co/Qwen/Qwen3.5-9B/blob/main/LICENSE) | Qwen team, Alibaba Cloud. GGUF by Unsloth | Cleared |
| [ADI Qwen3.5 4B](https://huggingface.co/AdvancedDataIntelligence/adi-qwen3.5-4b-glm5.2-general-GGUF) `adi-everyday`, optional | Another Everyday | `596391b` | [Apache-2.0](https://huggingface.co/AdvancedDataIntelligence/adi-qwen3.5-4b-glm5.2-general-GGUF) | Advanced Data Intelligence | Cleared as a download only |

The original Qwen3.5 models are published by [Qwen](https://huggingface.co/Qwen).

**About the ADI model.** Its card says it was trained on about 2,000 answers written by the GLM-5.2 model (distillation). The open GLM-5.2 weights are MIT-licensed. Z.ai's hosted service has terms that forbid using it to train competing models, and the card does not say which of the two was used. The prompts came from [Dolly-15k](https://huggingface.co/datasets/databricks/databricks-dolly-15k), which is CC BY-SA 3.0. The card advises users to review the teacher model's terms for their own use. It is not installed by default. To use it, add `--with adi-everyday` and set `everyday = "adi-everyday.gguf"` in the config.

## Speech models

| Component | Used for | Version | Licence | Credit | Status |
|---|---|---|---|---|---|
| [Whisper base.en](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base.en) `whisper` | Speech to text when Parakeet is not there | `59eea95` | [MIT](https://github.com/openai/whisper/blob/main/LICENSE) | Copyright (c) 2022 OpenAI | Cleared |
| [Parakeet TDT 0.6B v2](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8) `parakeet` | Speech to text | `84b478d` | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | parakeet-tdt-0.6b-v2 by NVIDIA. Converted to ONNX and quantised by the sherpa-onnx project | Cleared |
| [Silero VAD](https://github.com/snakers4/silero-vad) `silero-vad` | Finds speech and pauses | sherpa-onnx release file | [MIT](https://github.com/snakers4/silero-vad/blob/master/LICENSE) | Copyright (c) 2020-present Silero Team | Cleared |
| [Joe voice](https://huggingface.co/rhasspy/piper-voices/tree/58a8b9408e89ae616f72cdef2df05ebce43aa58d/en/en_US/joe/medium) `voice-joe` | Speaks (default) | `58a8b94` | [CC0-1.0](https://creativecommons.org/publicdomain/zero/1.0/) | [Open Home Foundation voice datasets](https://github.com/OHF-Voice/voice-datasets) | Cleared |
| [Alba voice](https://huggingface.co/rhasspy/piper-voices/tree/58a8b9408e89ae616f72cdef2df05ebce43aa58d/en/en_GB/alba/medium) `voice-alba` | Speaks | `58a8b94` | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | See below | Cleared, credit required |

- **Whisper** is a conversion of [OpenAI's Whisper](https://github.com/openai/whisper) for sherpa-onnx. The converted copy states no licence of its own, so the original MIT licence is assumed to apply.
- **Parakeet** is the recogniser Orbit uses, and Whisper the one it falls back on. `--skip parakeet` leaves it out. Ben cleared it on 2026-12-18 and made it the default on the same day. NVIDIA publishes the [original weights](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) under CC BY 4.0, which allows commercial use and asks for credit and a note of changes. The copy that is downloaded was converted to ONNX and quantised to 8 bit by the sherpa-onnx project, and states the same licence.
- **Both voices** are pinned to a version retrained from openly licensed bases. Do not swap in copies made before 9 November 2026, including the ready-made sherpa-onnx packages. Those had a different base with research-only terms.
- Each voice's `MODEL_CARD` is stored next to it. At run time Orbitpat adds technical metadata to a temporary copy. The downloaded file is not changed.

### Credit for the Alba voice

The Alba voice is based on these works, both licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/):

- Valentini-Botinhao, Cassia; Yamagishi, Junichi. (2019). *Alba speech corpus*. University of Edinburgh. https://doi.org/10.7488/ds/2506 ([download page](https://datashare.ed.ac.uk/handle/10283/3270))
- Bakhturina, Evelina; Lavrukhin, Vitaly; Ginsburg, Boris; Zhang, Yang. (2021). *Hi-Fi Multi-Speaker English TTS Dataset*. NVIDIA. https://www.openslr.org/109/

Changes: the Piper project trained a speech model on these recordings. Neither group endorses Orbitpat.

## Offline Wikipedia

| Component | Used for | Version | Licence | Credit | Status |
|---|---|---|---|---|---|
| [python-libzim](https://github.com/openzim/python-libzim) with libzim `libzim` | Reads the offline Wikipedia | 4.1.0 | [GPL-3.0-or-later](https://github.com/openzim/python-libzim/blob/v4.1.0/LICENSE) | The openZIM project and contributors | Cleared |
| [Simple English Wikipedia](https://simple.wikipedia.org), introductions `wiki-simple` | Facts | 2026-09 | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) | Wikipedia contributors | Cleared, credit required |
| [English Wikipedia](https://en.wikipedia.org), introductions `wiki-intros`, optional | Facts | 2026-09 | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) | Wikipedia contributors | Cleared, credit required |
| [English Wikipedia](https://en.wikipedia.org), full text `wiki-full`, optional | Facts | 2026-06 | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) | Wikipedia contributors | Cleared, credit required |

- **libzim** is a separate download, like espeak-ng. Orbitpat loads it only in a sandboxed process that looks up articles. The licence text is in its folder. The package also contains the C++ libzim and [Xapian](https://xapian.org) (both GPL-2.0-or-later), [ICU](https://icu.unicode.org) (Unicode licence), [Zstandard](https://github.com/facebook/zstd) (BSD) and [liblzma](https://tukaani.org/xz/) 5.2 (public domain). Its source is at [python-libzim 4.1.0](https://github.com/openzim/python-libzim/tree/v4.1.0) and [libzim](https://github.com/openzim/libzim).
- **The ZIM files** are made and hosted by [Kiwix](https://kiwix.org). Orbitpat does not change them. It takes a few sentences from an article for the model to read, and names the article and the licence with them.

## Map

| Component | Used for | Version | Licence | Credit | Status |
|---|---|---|---|---|---|
| [GeoNames](https://www.geonames.org) `map-data` | Names and positions of towns | 2026-12-19 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | GeoNames | Cleared, credit required |
| [Natural Earth](https://www.naturalearthdata.com) `map-data` | Outlines of countries and lakes | 5.1.1, border lines 5.1.0, lakes 5.0.0 | [Public domain](https://www.naturalearthdata.com/about/terms-of-use/) | Made with Natural Earth | Cleared |

- **Changed by Orbitpat:** both are in one file, which [tools/map](tools/map) builds and this project hosts, because GeoNames replaces its files every day. It has fewer columns, rounded outlines, some more English and short names, and no country for places in disputed areas or at disputed borders. The notes at its top say so too. GeoNames gives its data "as is", without any warranty.
- **Borders** are drawn as Natural Earth had them in 2022. Disputed areas belong to no country here.

## From your system

Orbitpat also runs programs that your Linux distribution provides: Python, Tk, bubblewrap, FFmpeg, curl, git and the PulseAudio tools.
