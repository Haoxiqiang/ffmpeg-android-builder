# FFmpeg Android CMake Maker

简体中文 · [English](README_EN.md)

每个 ABI 只需打包一个 `libffmpeg.so`，其中包含 FFmpeg 9.1、命令行入口和 JNI。AAR 另含 Java 接口。

用 ExoPlayer 播放 H.264 和 AAC-LC，见 [Media3 扩展](android/ffmpeg-media3/README.md)。

## 构建一个 arm64 AAR

以下命令在仓库根目录执行，生成适合本地转封装和音频转码的精简版，最低支持 Android API 26。

需要 Android SDK（Platform 36）、NDK、JDK 17 或 21、CMake 3.22+、Python 3、`shasum`、`pkg-config`、`curl` 和 `tar`。SDK 和 NDK 使用不含空格的绝对路径。Linux 依赖见 [Dockerfile](tools/docker/Dockerfile)。

```bash
export ANDROID_SDK_HOME="$HOME/Library/Android/sdk"
export ANDROID_NDK_HOME="$ANDROID_SDK_HOME/ndk/28.2.13676358"

./build.sh --target=aar --profile=cloak-remux-min -abis=arm64-v8a
```

示例使用 macOS 路径，请按本机安装位置修改 SDK 路径和 NDK 版本。

将 `android/ffmpeg/build/outputs/aar/ffmpeg-release.aar` 复制到应用的 `app/libs/`，在 `app/build.gradle.kts` 中添加依赖。

```kotlin
dependencies {
    implementation(files("libs/ffmpeg-release.aar"))
}
```

## 选择构建配置

| `--profile` | 适用场景 | 默认 API / ABI | arm64 动态库 |
| --- | --- | --- | ---: |
| `default` | 通用转码，保留 FFmpeg 默认组件 | 21 / 四种 ABI | 21.2 MiB |
| `cloak-remux` | 启用 `--enable-small`，保留常用编解码器 | 26 / 两种 ARM | 15.1 MiB |
| `cloak-remux-min` | 本地 TS、HLS 转 MP4，音频转 AAC。无网络协议和视频编码器 | 26 / 两种 ARM | 4.1 MiB |

体积来自 [9.1 构建记录](docs/ffmpeg-9.1.md#matrix-results)，指单个 `.so`。两种 ARM 是 `armeabi-v7a` 和 `arm64-v8a`，四种 ABI 还包括 `x86` 和 `x86_64`。

**`./build.sh` 默认用 `default`，直接运行 Gradle 默认用 `cloak-remux`。** 用 `-android=26` 覆盖最低 API，用 `-abis=arm64-v8a,x86_64` 同时支持 arm64 手机和 x86_64 模拟器。

### 输出文件

| 需要的产物 | `./build.sh` 参数 | 输出路径 |
| --- | --- | --- |
| 单个 JNI 库和构建清单 | `--target=android`（默认） | `output/android/<abi>/` |
| Java 接口和 JNI 库 | `--target=aar` | `android/ffmpeg/build/outputs/aar/ffmpeg-release.aar` |
| FFmpeg 静态库和头文件 | `--target=static` | `output/static/{lib,include}/<abi>/` |
| 分开的 FFmpeg 动态库和头文件 | `--target=shared` | `output/{lib,include}/<abi>/` |

手动接入时，只复制本次构建的 `libffmpeg.so` 到 `app/src/main/jniLibs/<abi>/`，同时更新 [FFmpeg.java](java/com/haoxiqiang/ffmpeg/FFmpeg.java) 和 [R8 规则](android/ffmpeg/consumer-rules.pro)。其他 ABI 目录可能留有旧文件。

## 在 Android 中调用

在工作线程执行。每个参数占一个字符串，省略开头的 `ffmpeg`。下面把 WebM 的第一条音轨转成 AAC，`outputPath` 指向可写的 `.m4a` 文件。

```java
import com.haoxiqiang.ffmpeg.FFmpeg;

// 在工作线程的方法内
String[] args = {
    "-i", inputPath, "-map", "0:a:0", "-vn",
    "-c:a", "aac", "-b:a", "128k", outputPath
};
FFmpeg.Result result = FFmpeg.executeWithOutput(args);
if (result.exitCode != 0) {
    android.util.Log.e("FFmpeg", result.output);
}
```

- 只需要退出码时用 `FFmpeg.execute(args)`。查版本用 `FFmpeg.version()`。
- 需要进度或取消时，用 `FFmpeg.createSession(args)` 创建一次性任务，用 `session.setProgressCallback(...)` 注册回调后调用 `session.execute()`。从其他线程调用 `session.cancel()` 只取消该任务。
- 同一进程内的命令串行执行。捕获输出时会临时重定向整个进程的 stdout 和 stderr，最多保留 1 MiB。

## 精简版命令示例

```bash
# TS 转 MP4，直接复制兼容的音视频流
ffmpeg -i input.ts -c copy output.mp4

# MKV 转 MP4，保留视频，只把音频转成 AAC
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 -c:v copy -c:a aac -b:a 128k output.mp4

# 保留前五个视频包
ffmpeg -i input.mp4 -map 0:v:0 -c copy -bsf:v trim=start_type=pkt_index:start=0:end_type=pkt_index:end=5 first-five.mp4
```

按包裁剪时，独立播放的片段应从关键帧开始，并考虑帧重排序。要去掉旋转元数据，用 `-bsf:v side_data=remove=displaymatrix`。

## 构建与发布

- [构建参数和缓存](docs/build-flow.md) · 并行构建用 `--abi-jobs=2 --jobs=8`。Android 和 AAR 需要同时导出静态库和头文件时加 `--export-static`。
- [外部库](docs/external-libraries.md) · 精简版内置 Opus 解码器，只有需要外部 libopus 时才加 `--enable-libopus`。启用 libx264 或 libx265 会同时启用 `--enable-gpl`。
- [Android 示例、分 ABI 打包和 Maven 发布](android/README.md) · [完整文档索引](docs/README.md)

基于 [Javernaut/ffmpeg-android-maker](https://github.com/Javernaut/ffmpeg-android-maker)。构建脚本沿用 [MIT 许可证](LICENSE.txt)。发布时请核对 FFmpeg 和所选外部库的许可证。

## Quetta TV 静态播放库

```bash
./build.sh --target=static --profile=quetta-tv -abis=armeabi-v7a,arm64-v8a,x86_64
```

默认构建两种 ARM 架构，API 28，启用汇编和 dav1d，另需 Meson、Ninja、NASM 和 xz。
每个 ABI 的 `output/static/lib/<abi>/` 包含 avformat、avcodec、avutil、swscale、swresample 和 dav1d 六个静态库，头文件位于 `output/static/include/<abi>/`。
应用自行链接 JNI 并通过 Media3 提供数据源。该配置只用于静态播放库，不生成 AAR。

修改播放格式时，维护 `config/profiles.sh` 中的组件列表，并同步检查 Quetta 的 `FfmpegLibrary.getCodecName()` 和 `extractor.cc`。
`scripts/ffmpeg/verify-quetta.py` 在每次发布前检查解码器、容器、内部探测器和位流滤镜，拒绝网络、协议、编码器、输出封装器和 CLI。

Quetta 的 Gradle 入口为 `python3 scripts/quetta-tv.py [ABI]`，锁定 NDK 28.2.13676358，并串行处理共享目录的并发请求。可设置 `FFMPEG_JOBS` 控制编译并行度。离线构建可将原始归档放入 `FFMPEG_ARCHIVE_DIR`，校验值见 `config/archive-sha256.txt`。

仅对可信的本地源码使用 `FFMPEG_SRC`（干净的 FFmpeg 发布源码目录）或 `FFMPEG_ANDROID_BUILDER`（另一个 builder 的根目录）。前者优先，后者要求源码缓存带有匹配的归档标记。两种方式都会校验 RELEASE，并将当前源码内容摘要计入缓存键。归档标记无法证明解压后源码未被修改。
