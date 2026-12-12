# SDK 验收

在仓库根目录使用 Python 3.9 及以上版本。静态检查无需 Android SDK。
构建前按[构建指南](build-flow.md)配置 SDK、NDK 和 JDK。先用 `adb devices`
确认目标。仅连接一台模拟器时可省略序列号，真机需显式指定。

```bash
python3 -B -m unittest discover -s tests/acceptance
python3 -B -m unittest discover -s tests/native-consumer
python3 tools/verify/run.py plan --suite daily --serial emulator-5554
python3 tools/verify/run.py run --suite static
python3 tools/verify/run.py run --suite smoke --abi arm64-v8a --serial emulator-5554
python3 tools/verify/run.py run --suite daily --abi arm64-v8a --serial emulator-5554
```

## 日常验收控制在 10 分钟内

已有匹配的 APK 时先跑 `daily`。首次构建单独执行，构建耗时不计入设备测试。
默认 CPU 渲染。测试 GLES 时追加 `--renderer gles`。两条路径分别验收。

| 任务 | 单独运行的参数 | 通过条件 |
| --- | --- | --- |
| 功能回归 | `--case device.regression` | 转换、SAF、播放、切换和回退通过 |
| 播放短测 | `--case device.playback-quick` | 两次重建、四次 Seek、连续播放 30 秒，时钟偏差 P95 ≤ 100 ms |
| JNI 短测 | `--case device.jni-quick` | 100 条混合命令、运行中和排队取消各 10 次、3 组采样 |

日常用例单独或组合执行时，共用 9 分钟预算，包含设备探测。仅运行 `matrix` 或
`ktx` 时同样适用。预留约 1 分钟清理和归档。超时终止当前用例，
未启动的用例标记为 BLOCKED。输入一致时仅复用通过的功能用例。
JNI 短测核对第 0、50、100 条命令的原始采样，保存到 `metrics/jni-quick.json`。
复用时从已校验的日志恢复这三组采样。每轮取消前检查进程是否持有 `cancel.mp4`，
取消后确认运行线程和排队线程都已退出、输出文件描述符已关闭，再执行下一条命令。
`jni_cancel_released` 记录通过检查的轮数，短测要求 10 轮，完整测试要求 100 轮。
旧版 APK 缺少该字段时需重建测试 APK。

短测不能生成 JNI 长稳基线，也不能替代发布前的两小时长稳和性能复测。

## 套件

| 套件 | 实际执行内容 |
| --- | --- |
| daily | 功能回归、播放短测和 JNI 短测，使用已有 APK |
| saf | 单独验证文件和管道读写、取消、失败清理及 API 29 以上的 MediaStore |
| picker | 在专用 AOSP 模拟器上操作系统文档选择器，验证授权、转封装和释放 |
| trace | 用 Perfetto 采集 30 秒稳态播放的[分段耗时](#播放分段耗时)，每次重跑 |
| surface | 独立检查 CPU 绘制时的同步文件增长，不启动播放器 |
| static | ELF 校验器、构建参数、下载和缓存测试 |
| smoke | Gradle 构建 SDK、发布到本地 Maven、生成两个 APK，运行 JNI、转换、播放回归 |
| package | API 基线、NDK C 链接、独立 Maven 消费工程，最小配置另查组件和头文件 |
| ktx | 校验独立 Kotlin 消费 APK 的核心库和样本，在设备上验证协程和取消 |
| regression | 已构建 APK 的功能回归和 30 秒播放循环，含两次播放器重建和四次 Seek |
| jni-calibration | [单轮 JNI 校准](#jni-资源基线)，9 分钟预算，每次实跑，不启动播放器 |
| jni-controls | [JNI 分组对照](#jni-分组对照)，仅取消、仅命令和空载采样共用 9 分钟预算 |
| jni-continuity | [同进程 JNI 诊断](#同进程-jni-诊断)，连续两轮共 2,000 条命令，9 分钟预算 |
| soak | JNI 混合命令与取消，播放器和 Surface 重建、500 次 Seek、连续播放两小时 |
| benchmark | 短素材和循环至约 60 秒的转封装、Opus 转 AAC |
| full | 当前 Profile 的静态、构建、打包、回归、长稳和基准测试 |
| release | [发布流程](release.md)中指定真机的候选包校验、回归、长稳和基准测试 |

默认构建 `default` 的四个 ABI，最低 API 21。两个 Cloak 配置默认使用两个 ARM ABI 和 API 26。
`--api` 指构建目标，`--device-api` 和 `--device-abi` 限制实际运行环境。
`package` 和设备套件直接使用已有产物，切换 Profile 后先构建相应 APK。
`plan` 只检查当前磁盘和连接设备，构建前缺少产物时会显示 BLOCKED。

### 单独验证消费工程

`package.native` 需要对应 ABI 的 NDK、原生库、安装头文件及校验清单。它编译并链接
[独立 C 消费工程](../tests/native-consumer/consumer.c)，检查七个 FFmpeg 库的代表性符号、
Java 声明的 JNI 方法和 Compact JNI 的导出边界。它不会在 Android 上执行 C 代码。

`ktx` 复用[独立 Kotlin 工程](../android/ffmpeg-ktx/README.md)的 APK。
CI 对核心库和 Kotlin 扩展指定同一个版本，在默认配置下验证 API 35 和最低 API。
测试设备、APK、原生库、样本或规则变化时会重新执行。

```bash
python3 tools/verify/run.py run --case package.native
python3 tools/verify/run.py run --suite ktx --serial "$ANDROID_SERIAL"
```

功能回归在 API 29 及以上还会向系统 MediaStore 写入两条仅本应用可见的待发布视频，
转封装后回读轨道和首个样本，最后删除两条记录。旧版系统标记为 `UNAVAILABLE_API_29`，
其余 13 项本地提供方检查照常运行。

## 继续上次任务

```bash
python3 tools/verify/run.py resume --run "$run_id" --serial "$ANDROID_SERIAL"
python3 tools/verify/run.py run --case device.jni-soak --serial "$ANDROID_SERIAL"
python3 tools/verify/run.py run --case static.elf --case static.shell --force
python3 tools/verify/run.py compare "$before" "$after"
```

从终端首行取得运行 ID。播放期间可在另一终端执行
`python3 tools/verify/progress.py "$run_id"`，追加 `--series` 输出所有完整采样。
它只读取归档，不连接设备。长稳用例显示 `UNFINISHED` 表示没有最终判定，
可能仍在执行，也可能已经中断。恢复前先确认原任务已停止。

每个用例结束后，报告写入 `stats/verification/<id>/`。
`report.md` 便于阅读，`junit.xml` 供 CI 使用，`results.json` 记录判定和复用来源。
`manifests/` 保存输入指纹的原始字段，`logs/` 和 `metrics/` 保存输出和采样。

完整记录另存于 `~/.cache/ffmpeg-android-builder/verification/`，可通过
`FFMPEG_VERIFY_HOME` 指定长期存储目录。不要将该目录放在构建清理范围内。
清除本地 stats 后仍可按 ID 恢复。恢复会生成新 ID，保留原始记录。

- 只复用同一用例、输入指纹相同且原始日志、结果和输入快照校验通过的 PASS。
- APK 或测试 APK、原生库、样本、设备系统、页大小及用例规则变化会使对应设备记录失效。
  模拟器还核对 CPU 编号范围和 SurfaceFlinger 报告的 GLES 信息。
- 强制复测一旦开始，旧通过记录即失效。FAIL、BLOCKED 和 INTERRUPTED 均返回非零退出码。
- Gradle 构建始终进入原有增量构建逻辑。性能和长稳每次重跑，中断的播放时长不累计。
- CI 上传运行记录。跨主机复用需要同一可信归档和相同输入，不自动导入 PR 产物。

用例组合和阈值见 [suites.json](../tests/acceptance/suites.json) 和
[thresholds.json](../tests/acceptance/thresholds.json)。替换素材后检查实际内容并更新
[fixtures.json](../tests/acceptance/fixtures.json)。设备端同时检查源码样本与 APK 条目。

## 最低版本 SAF 检查

使用匹配的 SDK 和测试 APK。以下两条命令分别在对应的 ARM64 模拟器上执行。
`--device-api` 限制设备实际版本，`--api` 指构建目标。两个版本分别归档。

```bash
python3 tools/verify/run.py run --suite saf --profile default --abi arm64-v8a --device-api 21 --serial "$SERIAL_21"
python3 tools/verify/run.py run --suite saf --profile cloak-remux-min --abi arm64-v8a --device-api 26 --serial "$SERIAL_26"
```

检查 13 个步骤，覆盖文件和管道转封装、暂存、读写失败、权限拒绝、取消及后续恢复。
`saf_stall=PASS` 表示直接和暂存两种模式都能取消停读的管道。
API 29 以下要求 `saf_media_store=UNAVAILABLE_API_29`，报告中 `saf_media_store_checked=0`。
API 29 起必须通过系统 MediaStore 的新建、写入、读取及清理。完整回归执行相同检查。
私有测试 Provider 不覆盖系统文档选择器的授权与撤销。

## 系统文档选择器

`picker` 会操作前台界面。使用独立、已解锁的 AOSP 模拟器，需 API 26 或以上，
并安装 `com.android.documentsui` 和 `com.android.externalstorage`。已在 API 26
验证。没有匹配的目录导航栏或保存控件时测试失败。该套件不在 daily 中自动运行。

```bash
python3 tools/verify/run.py run --suite picker --profile cloak-remux-min --abi arm64-v8a --device-api 26 --serial "$SERIAL_26"
```

测试在 Download 下新建随机目录，推送固定输入。先取消选择，再通过
`ACTION_OPEN_DOCUMENT` 获取输入，保留读权限并关闭页面。新页面通过
`ACTION_CREATE_DOCUMENT` 创建输出，转封装后读回 10 个 H.264 样本。
结束时检查两个 URI 的读写权限均已释放，主机只删除本轮的两个文件和空目录。
若设备断连，检查 Download 下本次创建的 `ff-<12 位十六进制字符>` 目录。系统选择器和存储提供程序 APK 的摘要也参与复用。
需要实际重跑界面时追加 `--force`。

## 播放分段耗时

在同一台 API 29 以上设备使用相同的 default APK、视频和屏幕方向。先按下列命令
准备独立 Python 环境。仅 trace 套件需要 Perfetto 的 protobuf 定义。

```bash
python3 -m venv build/trace-tools
build/trace-tools/bin/python -m pip install perfetto==0.59.1
for renderer in cpu gles; do
  build/trace-tools/bin/python tools/verify/run.py run --suite trace --renderer "$renderer" --serial "$ANDROID_SERIAL"
done
```

每轮录制 60 秒，复用播放短测的操作与阈值。只统计预热结束后、完整落在
`ffmpeg.playbackWindow` 内的调用。缺少窗口、记录丢失、渲染路径混用或提交次数与
播放器渲染帧数相差超过 2 帧时该轮失败。慢设备若在录制结束前无法完成播放窗口，
需检查启动及安装耗时。原始记录保存在本轮的 `metrics/playback.perfetto-trace`，
`python3 tools/verify/progress.py "$run_id"` 可校验日志和记录摘要。

`report.md` 列出每个阶段的调用次数、P50 和 P95。解码可与提交并行，分位数不能相加。
`receive` 包含需要更多输入和流结束的调用。没有等待空闲缓冲区时，该项次数为 0，
耗时留空。提交时间包括排队和阻塞，无法推导 GPU 完成时间或屏幕显示延迟。

要区分窗口等待和像素复制，先按[扩展播放样本](#扩展播放样本)打包两条 720p30 样片，
然后在同一台设备上依次运行。每轮都会重新录制。

```bash
for clip in 720p30 720p30-rotate90; do
  build/trace-tools/bin/python tools/verify/run.py run --suite trace \
    --renderer cpu --trace-clip "$clip" --serial "$ANDROID_SERIAL"
done
```

四次随机跳转仍使用原来的 20 秒视频。完成跳转后，播放器切换到指定的 4 秒样片，
循环播放并预热 2 秒，再采集 30 秒。验收会核对 APK 内的样片摘要、实际文件名和旋转角。
FFmpeg 标注的逆时针 90° 对应 Media3 的顺时针 270°。

CPU 的 `postRGBA` 包含 `lockWindow`、`copyRGBA` 或 `rotateRGBA`、`unlockAndPost`。
各段调用数均应与渲染帧数相差不超过 2。切换到下一循环时，片尾帧可能相对下一段起点
标记为负值。报告用 `media3_boundary_samples` 记录换算次数，另存首个原始时间戳和播放位置。

### 定位丢帧

查看 `report.md` 的 Drop counter updates 或 `results.json` 对应结果的 `drop_events`。
每行代表 Media3 更新丢帧计数的时刻，相对采集窗口起点计时。跳到关键帧时一次可能丢弃
多个缓冲区。输入与解码器丢弃数之和必须等于本轮记录的 `media3_dropped_frames`，
少记或多记都判为失败。旧版追踪缺少这些标记，无法补算丢帧时间。

| 字段 | 如何读 |
| --- | --- |
| `post_ms`、`lock_ms` | 上一次已完成的画面提交耗时，以及其中锁定窗口的耗时。GLES 没有单独的窗口锁定记录 |
| `gap_ms` | 上次提交结束到本次计数更新的时间。连续丢帧可能对应同一次提交 |
| `output_wait_ms` | 计数更新时，解码线程已等待空闲输出缓冲区的时长。这段等待可以与提交重叠 |
| `work_gap_max_ms`、`work_gap_total_ms` | 上次提交结束至丢帧之间，Media3 相邻两轮播放处理间隔的最大值和合计值 |

只使用窗口内完整的调用。没有匹配记录时显示 `—`。这些时间描述事件先后，不能单独判定丢帧原因。

`doSomeWork` 统计 Media3 每轮处理音视频的耗时。`workGap` 从上一轮结束算到下一轮开始，
包含正常的定时等待、其他消息处理和可能的调度延迟。两次事件在同一轮内时，间隔记为 0。
如果窗口内有多个线程提交画面，或追踪缺少对应标记，报告省略无法归属的指标。

可在安装了 Perfetto 的环境中离线重算旧记录，无需设备。命令会先校验日志和原始追踪的
SHA-256，再将新指标输出到 `reanalysis`。原始报告、验收结论和缓存保持不变。

```bash
build/trace-tools/bin/python tools/verify/progress.py "$run_id" --reanalyze
```

如果旧版 APK 未写入丢帧标记，且计数器报告了丢帧，重算会报告计数不符。发布前仍需重新采集。

## CPU 播放时文件描述符持续增长

使用同一台设备和同一套 APK 做对照。测试用的空 Activity 只在 debug 版本注册。

```bash
python3 tools/verify/run.py run --suite surface --serial "$ANDROID_SERIAL" --force
python3 tools/verify/run.py run --case device.playback-quick --renderer cpu --serial "$ANDROID_SERIAL" --force
python3 tools/verify/run.py run --case device.playback-quick --renderer gles --serial "$ANDROID_SERIAL" --force
```

`surface` 通过 Android 的 `SurfaceHolder.lockCanvas()` 交替绘制两种纯色。
预热 10 帧后，每 40 帧统计一次进程持有的 `sync_file`，共测 120 帧。
连续三个窗口各增加至少 20 个时判定失败。播放短测同时记录总 FD 和同步文件的起止数量。
如果纯色对照也持续增长，先对比系统镜像和图形后端。对照结果不豁免播放失败，
GLES 通过也不能代替 CPU 验收。

## JNI 资源基线

每轮包含 1,000 次命令、100 次运行中取消和 100 次排队取消。
每 50 次采样一次，含初始值共 21 组。忽略前 250 次预热，
对后续三个 250 次窗口分别取中位数。连续两次增长时取较小的增量，单次跳升记为零。
FD、线程数、Native Heap 字节和 RSS KiB 分开判断。

在同一台设备上使用相同 APK 和验收脚本，分至少三次运行以下命令。每次独立归档，
限时 9 分钟。慢设备可用 `--case device.jni-soak` 完成同一负载。超时或中断的记录不可用。

```bash
python3 tools/verify/run.py run --suite jni-calibration --serial "$ANDROID_SERIAL"
```

每次启动时记下终端打印的运行 ID。可在另一终端查询进度，也可在结束后离线复核。

```bash
python3 tools/verify/progress.py "$run_id" --jni
```

`latest` 是最后一组完整采样。`window_medians` 在第 500、750、1,000 条命令后依次列出
三个窗口的中位数。追加 `--series` 可查看所有采样。中断或尚未写完的日志不能证明通过。
在 daily 或 release 等组合套件中，`--jni` 只查看 JNI 记录。100 条命令的短测没有完整窗口。

检查每轮的 `metrics/jni.json` 和 `logs/device.jni-soak.log`，排除持续泄漏后，
用三个不同 ID 生成待审核阈值。为发布校准时，使用指定 ARM64 真机和 default 配置。

```bash
python3 tools/verify/run.py baseline "$run1" "$run2" "$run3" > /tmp/jni-baseline.json
```

生成时逐轮校验输入指纹和原始日志摘要，从日志重算 21 组采样的资源趋势及最大取消耗时，
再和 `metrics/jni.json`、`results.json` 交叉核对。命令或取消次数不完整、重复上报、
采样记录不一致、重复日志、测试负载或趋势算法变化都会拒绝生成。工具将建议的仓库路径写到标准错误。
审核通过后保存到该路径。模拟器和真机分别校准，不能共用阈值。
每项阈值取干净运行中的最大持续增量。基线文件保留校准输入指纹、各轮 ID、日志摘要和测量值。
原始归档留在校准机。发布时会从基线内的测量值重算阈值，核对设备、配置、样本、
`JniSoak.java` 和趋势算法，并固定整轮使用的基线文件摘要。

无基线时普通测量标注未校准。发布预检发现基线缺失或无效时返回 BLOCKED，
不安装 APK。发布过程中任何用例失败或受阻，尚未开始的用例均标记为 BLOCKED。

### 同进程 JNI 诊断

若几次校准都出现增长，先用同一进程再跑一轮，观察增长是否延续。需要重新构建包含
`jni-continuity` 的测试 APK。此用例每次实跑，独立于日常回归、校准和发布套件。

```bash
python3 tools/verify/run.py run --suite jni-continuity --serial "$ANDROID_SERIAL"
python3 tools/verify/progress.py "$run_id" --jni --series
```

一次 instrumentation 内连续两次调用同一套 JNI 负载。两轮之间不重装 APK、不重启进程。
检查四个起止标记的顺序、进程号和时间，每轮单独核对 1,000 条命令、100 组取消及 21 组采样。
`metrics/jni-continuity.json` 按原始顺序保留 42 组采样。进度查询以累计命令数显示，
第 1,000 条处有两条记录，分别为第一轮结束和第二轮开始。`boundary_delta`
记录这两次即时采样的差值，包括第二轮重新准备输入和测试对象的开销。

查看 `window_medians` 时，先比较第 1,000 和 2,000 条处的中位数。
`*_tail_delta` 是两轮最后 250 条命令的中位数之差，正数表示第二轮更高。
再对照第二轮各窗口，区分边界跳升和连续增长。`phase1_*`、`phase2_*` 的增长值按原校准
算法各自计算。通过仅说明负载和采样完整，两轮共用进程，均不能作为独立校准记录。

### JNI 分组对照

混合负载下资源持续增长时，用同一设备和同一套 APK 分开运行以下三组。每组重新启动
instrumentation，共 20 批，开始前和每批结束后各采样一次。先重新构建包含这些用例的测试 APK。

| 用例 | 每批工作 | 主要观察项 |
| --- | --- | --- |
| `device.jni-cancel` | 5 次运行中取消和 5 次排队取消 | 取消后的工作线程退出、输出文件关闭、堆变化 |
| `device.jni-commands` | 50 条命令，包括转封装、转码、坏输入和日志回调 | 同步执行及错误恢复后的资源变化 |
| `device.jni-sampling` | 等待和采样，不执行 FFmpeg 命令 | 进程空闲、读取资源计数和上报本身的波动 |

```bash
python3 tools/verify/run.py run --suite jni-controls --serial "$ANDROID_SERIAL"
python3 tools/verify/progress.py "$run_id" --jni
```

用 `--case` 加表中用例名可单跑一组。各组每次实跑，均不能生成基线。查看
`controls` 下每组的 `latest.batch` 和 `window_medians`。跳过前 5 批预热，
比较第 6–10、11–15、16–20 批的中位数。结束后同一查询会核对通过组的日志、采样和汇总。
三窗齐全后，`heap_window_delta_bytes` 表示末窗与首窗的 Native Heap 中位数之差。
`median_heap_delta_bytes_per_batch` 是第 6 到 20 批各自相对前一批的变化量中位数。
若前者为负、后者为正，可用 `--series` 检查是否有一次突降掩盖了多次小幅增长。
空载组每批只采样一次，适合检查采样开销。不要从其他组的测量值中直接扣除空载增量。

命令组和空载组每批至少 6 秒，取消组按实际完成时间采样。各进程初始内存和采样间隔有差异，
重点看各组内的变化。单次增长只用于选择复测对象，无法据此确定泄漏来源。

## 扩展播放样本

日常回归使用仓库内的固定样本。需要验证不同分辨率、帧率、码率、旋转、颜色范围和 GOP 时，
使用带 libx264 的主机 FFmpeg 与 ffprobe 生成 14 段四秒的 H.264/AAC 视频。
生成器会检查流属性、关键帧和时间戳。生成的文件仅随本次测试 APK 打包。

```bash
python3 tools/verify/playback-fixtures.py generate
./android/gradlew -p android -PffmpegProfile=default -PffmpegAbis=arm64-v8a \
  -PffmpegPlaybackFixtures="$PWD/stats/playback-fixtures" \
  :app:assembleDebug :app:assembleDebugAndroidTest
python3 tools/verify/run.py run --suite matrix --abi arm64-v8a --serial "$ANDROID_SERIAL"
```

可在生成时追加 `--case 480p24` 缩小范围。以运行快照中的 matrix 列表为准。
测试逐条检查解码器选择、首帧、音频推进和尾帧，记录首帧时间和丢帧数。
样片矩阵只验证可播放性。下方的色块检查覆盖渲染方向和像素值，无法验证视频元数据解析。

## 对比 CPU 和 GLES 渲染

使用同一 APK 和设备。省略 `--renderer` 时走 CPU 路径。渲染参数写入用例指纹，
切换路径后重新执行播放验收。GLES 仅用于 FFmpeg 软解的 8 位 I420 视频，
应用可在创建播放器前调用 `FfmpegRenderersFactory.setUseOpenGl(true)`。

```bash
python3 tools/verify/run.py run --suite regression --renderer gles --serial "$ANDROID_SERIAL"
python3 tools/verify/run.py run --suite matrix --renderer gles --serial "$ANDROID_SERIAL"
python3 tools/verify/run.py run --case device.playback-soak --renderer gles --serial "$ANDROID_SERIAL"
```

`device.regression` 用固定的 720p 视频填满三个输出槽，执行 flush，归还两帧后关闭解码器。
此时已归还的两个槽必须解除像素引用，播放器持有的第三帧必须仍指向原缓冲区。
`media3_returned_bytes` 记录前两个槽归还前的总容量。第三帧归还后，三个槽仍引用的
像素容量 `media3_retained_bytes` 必须为 0。两个指标都不代表进程 RSS。

API 24 及以上的 `device.regression` 还用 PixelCopy 从 Surface 读取画面。
CPU 路径使用行对齐的 RGBA 色块，覆盖奇数宽高和行尾填充。GLES 路径使用 YUV 色块，
覆盖 BT.601 和 BT.709 的全范围与有限范围。每条路径检查 0、90、180、270 度四个方向，
共 16 帧、64 个色块，各通道误差上限为 4。旧版 Android 标记 `UNAVAILABLE_API_24`。

仅修改 CPU 复制逻辑时，可先运行 `python3 -B -m unittest discover -s tests/native-consumer -p test_rgba.py`。
它用主机 C++ 编译器逐像素核对 336 组尺寸、旋转和行填充组合，无需启动模拟器。

循环播放预热两秒后读取 Media3 的视频解码器计数器，以差值记录实际渲染帧数
（`media3_rendered_frames`）、丢帧数（`media3_dropped_frames`）和跳至关键帧次数
（`media3_keyframe_skips`）。旧报告仅累计批量通知，可能漏掉不足 50 帧的尾批。
缺少渲染帧数的旧记录不能用于比较丢帧率。丢帧数用于诊断，当前未设置真机上限。

循环播放每 5 秒采集进程 FD、线程、Native Heap 和累计 CPU 时间，每 30 秒输出进度。
连续三个窗口各新增至少 30 个 FD 时提前判失败。该保护用于发现快速泄漏，
慢速增长仍需查看长稳记录。CPU 与 GLES 的结果分开报告。
