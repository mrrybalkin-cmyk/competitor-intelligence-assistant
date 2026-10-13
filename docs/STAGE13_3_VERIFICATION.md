# Stage 13.3 — Windows PyInstaller onedir acceptance

Дата: 2026-10-12. Scope: локальная сборка и verification; Stage 13.6 и публичный binary release не выполнялись.

## Baseline

- Repository: `C:\Users\admin\CodexWorkspace\pem08-v2`.
- Branch: `develop-v2`; accepted HEAD: `17bb9b87f98e7bb607e4315b949f71a1c852800b`.
- Origin: `https://github.com/mrrybalkin-cmyk/pem08.git`.
- Исходный worktree: изменены README, desktop launcher/runtime, workspace CSS и три smoke scripts; untracked packaging sources/tests и три diagnostic AI sources. Unrelated `.codexconfig.toml.txt` сохранён без изменений и исключён из commit.
- `build/` и `dist/` игнорируются repository policy. Production configuration/data не используются тестами и не включены в commit.

## Evidence classes

`AUTOMATED`: выполненная проверка либо явно обозначенное сохранённое automated evidence.
`MANUAL HOST`: результат, предоставленный пользователем из обычной Windows user session, вне Codex sandbox.
`NOT VERIFIED`: актуальный результат отсутствует.
`ENVIRONMENT-LIMITED`: проверка не может подтвердить UI из-за restricted execution context; это не automated UI PASS.

## Confirmed manual-host evidence

Пользователь подтвердил следующие результаты. Они не выдаются за наблюдение Codex или тест нового canonical EXE по его SHA.

1. Original package успешно открывает QtWebEngine и существующий Web UI в обычной Windows session без renderer exit 49.
2. После синхронизации desktop AI configuration в packaged app создан Notion URL source; выполнены Playwright capture, snapshot, OpenAI structured source analysis, persistence и отображение отчёта/оценок в CompetitionMonitor.
3. В packaged A/B #1 после удаления `dialog::backdrop` blur открыты dialogs «Добавить конкурента» и «Добавить источник». Ответ пользователя: «не дрожит». Нет jitter, flicker и частичной потери foreground dialog.

`A/B #1 HOST TEST = PASS`; `PACKAGED QT UI MANUAL HOST = PASS`; `QT MODAL COMPOSITING JITTER = PASS`.
`PACKAGED SOURCE INGESTION = PASS`; `PACKAGED OPENAI SOURCE ANALYSIS = PASS`; `PACKAGED OPENAI ANALYSIS = PASS`.

Старые `502 AI_PROVIDER_ERROR` относятся к неполному desktop `.env`, а не к установленному SSL/OpenAI packaging defect. LIVE AI в этой финализации не вызывался.

## Production changes

Подтверждённый CSS fix:

```css
dialog::backdrop { background: rgb(1 7 13 / 82%); backdrop-filter: none; }
```

Sticky header blur, rendering/state/network logic и Qt/Chromium security flags не изменены. GPU и Chromium sandbox не отключались; A/B #2 не выполнялся.

Сохранены Stage 13.3 onedir build, pinned desktop dependencies, frozen asset/browser paths, deferred renderer-failure cleanup и opt-in offline packaged probes. Normal writable runtime остаётся вне distribution. Test harness закрывает native error dialog только своего процесса, сохраняя failing exit code.

Удалены только собственные untracked diagnostic sources: `frozen_ai_probe.py`, `build_frozen_ai_probe.py`, `frozen_ai_desktop_context_probe.py`. Они не используются canonical build/harness. Сохранённые ignored diagnostic distributions/logs/evidence оставлены.

## Canonical build and distribution

Перед rebuild запущенных `competitionmonitor.exe` не было. `python build.py` выполнен из отдельного desktop venv вне repository. Version-matched browser source взят из предыдущего bundle, скопирован в isolated staging; packaged runtime не использует developer browser cache.

- Architecture: Windows PyInstaller `onedir`, `windowed`, no UPX; PyQt6/QtWebEngine, bundled Playwright Chromium, существующие frontend/FastAPI.
- EXE: `dist/CompetitionMonitor/competitionmonitor.exe`.
- EXE SHA-256: `6841adb427f852c3866bcb715fc96ef92b2699e75f0455e9b543eb5b3fc7e064`.
- Distribution: 1,461,846,825 bytes; 2,580 files.
- Chromium payload: 739,893,861 bytes; Qt payload: 510,750,496 bytes.
- Source и bundled `frontend/workspace.css` полностью совпадают. SHA-256: `e9097b9da1123d5810ddf2fb2c2f408ebf1d57b493ebce84ab24eeda0651189c`.
- Все frontend assets проверены через frozen FastAPI по build-manifest hashes; старого CSS bundle нет.
- Distribution audit: отсутствуют `.env`, configured API keys, user DB, uploads, screenshots, logs, `.git`, `.pytest-temp`, Codex config, build evidence и developer venv. Audit проверяет также desktop external config keys, не выводя значения.

## Acceptance matrix

| Gate | Result | Evidence class / scope |
| --- | --- | --- |
| BUILD.PY | PASS | AUTOMATED; canonical rebuild |
| PYINSTALLER ONEDIR / windowed / no UPX | PASS | AUTOMATED; build command and PE subsystem audit |
| competitionmonitor.exe / distribution layout | PASS | AUTOMATED |
| PACKAGED FASTAPI / health | PASS | AUTOMATED; canonical frozen backend |
| STATIC ASSETS / hashes / confirmed CSS | PASS | AUTOMATED; all frontend files |
| PACKAGED PLAYWRIGHT DRIVER | PASS | AUTOMATED; bundled child executable observed |
| BUNDLED CHROMIUM CAPTURE / PNG / clean shutdown | PASS | AUTOMATED; local-only capture, poisoned developer cache |
| FROZEN OPENAI REQUEST | PASS | AUTOMATED; existing diagnostic evidence, no new API call |
| FROZEN STRUCTURED PARSE | PASS | AUTOMATED; existing diagnostic evidence |
| FROZEN TLS / Qt-context request and parse | PASS | AUTOMATED; existing diagnostic evidence |
| PACKAGED QT UI | PASS | MANUAL HOST; original and A/B package |
| QT MODAL STABILITY | PASS | MANUAL HOST; A/B #1, both dialogs |
| PACKAGED SOURCE INGESTION / OPENAI SOURCE ANALYSIS | PASS | MANUAL HOST; Notion → capture → snapshot → structured analysis → saved UI report |
| CODEX QT RENDERER | ENVIRONMENT-LIMITED | restricted context; renderer exit 49, packaged and non-frozen |
| Missing config / blank API key | PASS | AUTOMATED; controlled packaged failure, no DB/backend |
| External desktop config | PASS | AUTOMATED; isolated config outside bundle; configuration-before-import tests |
| Different CWD / spaces / Cyrillic executable path | PASS | AUTOMATED; canonical and copied `Stage 13 Тест/CompetitionMonitor` capture |
| No writable runtime in dist | PASS | AUTOMATED; external runtime, distribution-CWD capture and final audit |
| Backend startup/stop, early close, port release | PASS | AUTOMATED; available sandbox lifecycle scenarios |
| Full Qt idle/workflow/active-operation lifecycle | ENVIRONMENT-LIMITED | no automated UI acceptance inferred |
| ORPHAN PROCESSES | 0 | AUTOMATED; PID plus creation-time tracking |
| LIVE AI CALLS BY CODEX | 0 | current finalization only; existing AI diagnostic evidence predates this run |
| WEB REGRESSION | PASS | AUTOMATED; final pytest and browser reruns, initial failure disclosed below |
| PACKAGED AGGREGATE MANUAL HOST | NOT RE-VERIFIED | NOT VERIFIED; Web/non-frozen aggregate regression PASS |
| PACKAGED IMAGE/PDF FILE PICKER | NOT VERIFIED | UI check ENVIRONMENT-LIMITED; no user manual picker result provided |
| Web Image/PDF uploads | PASS | AUTOMATED; browser smoke; does not prove native packaged picker |
| Clean Windows acceptance | NOT VERIFIED | Stage 13.6 pending |

Existing frozen diagnostic evidence: `build/frozen-ai-diagnostics/comparison.json`, `frozen.jsonl`, `frozen-desktop-context.jsonl`. Read-only review in `build/stage13-final/frozen-evidence-review.json` confirms canonical Python/diagnostic dependency versions match and `_ssl.pyd`, `libssl-3.dll`, `libcrypto-3.dll`, `certifi/cacert.pem` hashes match the successful frozen probe. This establishes applicability of existing evidence; it is not a fresh canonical provider request.

## Regression and limitations

- Targeted build/runtime/process tests: **36 passed**.
- Full pytest: **555 passed**; repeated after final harness changes.
- Startup smoke: PASS; keyless health, all static modules, graceful shutdown, production filesystem unchanged.
- Python compileall, JS syntax (`node --check`), Git whitespace check: PASS.
- Full browser UI smoke: first run failed in `browser_initial_source.py` while fetching the selected source after manual failed-URL addition. Original evidence retained in `build/stage13-final/browser-ui.log`. Cause not established; production logic was not changed to suppress the failure.
- Source assertion now reports source ID, response status and offline modal/selection state on failure. Isolated onboarding and two subsequent complete browser UI runs passed, including source/mutation races, aggregate/comparison, uploads, all three viewports and dialogs. Logs: `onboarding-diagnostic.log`, `browser-recheck.log`, `browser-confirmation.log`. Initial failure is not labelled a proven flake.
- Non-frozen desktop smoke and ordinary packaged Qt valid-config smoke fail UI readiness with renderer exit 49. They are ENVIRONMENT-LIMITED, not automated PASS. Packaged error-modal cleanup was rechecked; exit remains 1, backend stops, port releases, no child processes remain.
- No fresh manual test of the final canonical EXE by SHA is claimed; acceptance incorporates the supplied original/A/B host evidence and byte-identical canonical CSS.
- Evidence artifacts remain ignored under `build/stage13-final/`; production configuration and data fingerprints are preserved by the smoke harness.

## Licensing and deferred acceptance

Previous licensing findings are retained as review findings, not release approval: PyQt6/PyQt6-WebEngine GPL-3.0-only, Qt wheels LGPL v3, PyInstaller GPL with bundling exception, Playwright Apache-2.0, Chromium BSD/third-party notices, FFmpeg LGPL 2.1, PyMuPDF AGPL/commercial. Installed PyQt6/PyQt6-WebEngine metadata was rechecked and states `GPL-3.0-only`. No project `LICENSE` file was found at the repository root; none was created or changed.

Binary release licensing remains a separate gate. No GitHub Release, ZIP upload, installer/MSI, signing, VM or clean-Windows verification was performed.

Stage 13.6 remains pending: clean Windows install/run, native Image/PDF picker, aggregate manual host workflow, complete Qt idle/active-operation lifecycle and environment/dependency acceptance. These items do not become PASS through this local Stage 13.3 report.

## Git checkpoint limitation

Authorized commit attempt stopped at `git add`: `.git/index.lock: Permission denied`. The current Codex permission profile permits reading `.git` but not writing it; escalation is unavailable. No commit or push was performed. Local build acceptance is PASS; source checkpoint and remote synchronization remain incomplete until executed in a session with repository write permission. The unrelated config remains untracked and excluded.

STAGE 13.3 PYINSTALLER BUILD = PASS
