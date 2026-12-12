# FFmpeg Android CMake Maker

**简体中文** | [English](README_EN.md)

用于在 Android 上交叉编译 FFmpeg，并把常见的多个 FFmpeg 动态库聚合为每个
ABI 一个 `libffmpeg.so`，减少 `libavcodec.so`、`libavformat.so`、
`libavutil.so` 等拆分库带来的打包、加载和依赖配置，方便直接集成到 Android
项目或封装为 AAR。

项目通过 Bash 脚本完成源码下载、NDK 交叉编译和参数配置，再使用 CMake 将以下
内容链接到同一个动态库：

- FFmpeg 静态库
- 已启用的第三方静态库，例如 `libopus`、`libx264`、`libx265`
- FFmpeg CLI 入口、JNI 桥接和 Java 调用接口

最终产物结构很简单：

```text
output/android/<abi>/libffmpeg.so
```

构建脚本会同时检查产物是否包含文本重定位，以及是否意外依赖拆分的
`libav*.so`。

本项目基于
[`Javernaut/ffmpeg-android-maker`](https://github.com/Javernaut/ffmpeg-android-maker)
开发，保留原项目的下载与 Android 工具链配置，并增加静态构建、CMake 聚合、
JNI、Java 示例和 AAR 模块。

## SDK 构建和验证

除下列工具外还需要 Python 3 和 shasum。原 CMake 入口转发到
`./build.sh --target=android`。命令行默认 API 21 和四个 ABI，直接运行
Gradle 默认使用 cloak-remux 和 API 26。升级时需要同时替换 Java 包装层和 JNI 库。

```bash
./build.sh --dry-run --profile=cloak-remux-min
./build.sh --target=aar --profile=cloak-remux-min -abis=arm64-v8a
./tests/shell/build.sh
./tests/elf/run.sh
```

[Build and cache](docs/build-flow.md) · [AAR, Maven and device tests](android/README.md)

## FFmpeg 9.1 本地媒体处理

SDK 以 FFmpeg 9.1（Gauss）为目标版本。`cloak-remux-min` 支持 TS 和本地 HLS 转 MP4、
用 `-vn -c:a copy` 提取 AAC，以及将 WebM/MKV 中的 Opus 或 MP3、AC3、EAC3 转为 AAC。
这些操作使用原生编解码器，无需额外依赖。调用 `FFmpeg.execute` 时，将 `ffmpeg`
之后的参数逐个放入字符串数组。

```bash
ffmpeg -i input.webm -map 0:a:0 -vn -c:a aac -b:a 128k output.m4a
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 -c:v copy -c:a aac -b:a 128k output.mp4
ffmpeg -i input.ts -c copy output.mp4
ffmpeg -i input.mp4 -map 0:v:0 -c copy -bsf:v trim=start_type=pkt_index:start=0:end_type=pkt_index:end=5 first-five.mp4
```

最后一条命令保留前五个视频包。独立播放的片段应从关键帧开始，并考虑帧重排序。
可用 `-bsf:v side_data=remove=displaymatrix` 移除旋转信息。最小版关闭网络协议和视频编码器。
对于 VP8、VP9、AV1 视频的 WebM，可使用第一条命令仅转换音轨。详见[升级验证报告](docs/ffmpeg-9.1.md)。

## 快速开始

需要安装 Android SDK、Android NDK 和常用构建工具，包括 `cmake`、`ninja`、
`nasm`、`pkg-config`、`git`、`curl`、`tar`。Linux 环境可参考
[`tools/docker/Dockerfile`](tools/docker/Dockerfile)。

先配置 SDK 和 NDK 的绝对路径：

```bash
export ANDROID_SDK_HOME=/absolute/path/to/android/sdk
export ANDROID_NDK_HOME=/absolute/path/to/android/ndk
```

推荐使用统一的 CMake 构建入口：

```bash
./build.sh -abis=arm64-v8a,x86_64
```

完成后会得到：

```text
output/android/arm64-v8a/libffmpeg.so
output/android/x86_64/libffmpeg.so
```

不传 `-abis` 时默认构建 `x86`、`x86_64`、`armeabi-v7a` 和 `arm64-v8a`。

## 常用配置

```bash
# 指定 Android API Level
./build.sh -abis=arm64-v8a -android=24

# 启用外部库；它们也会被聚合进 libffmpeg.so
./build.sh -abis=arm64-v8a --enable-libopus

# 构建所有支持的非 GPL 外部库
./build.sh -abis=arm64-v8a -all-free

# 指定 FFmpeg 版本
./build.sh -abis=arm64-v8a --source-tar=9.1
```

支持的外部库包括：

- 非 GPL：`libaom`、`libdav1d`、`libmp3lame`、`libopus`、`libtwolame`、
  `libspeex`、`libvpx`、`libwebp`、`libfreetype`、`libfribidi`、
  `mbedtls`、`libbluray`、`libxml2`
- GPL：`libx264`、`libx265`

完整参数和已经验证的组合见
[`docs/external-libraries.md`](docs/external-libraries.md)。启用 `libx264` 或
`libx265` 会同时启用 FFmpeg 的 GPL 配置，发布产物前请确认对应的许可证义务。

## Android 集成

在 Android 示例首页打开 **Media3 FFmpeg Player**，可播放内置同步测试片或选择本地 MP4，比较 FFmpeg 与系统解码。独立扩展支持 H.264 和 AAC-LC 双软解，详见 [Media3 接入与发布](android/ffmpeg-media3/README.md)。

只复制本次构建所选 ABI 下的 `libffmpeg.so` 到应用的 `jniLibs`。其他 ABI 可能保留了旧产物。

```text
app/src/main/jniLibs/
├── arm64-v8a/libffmpeg.so
└── x86_64/libffmpeg.so
```

Java 包装层位于 `java/com/haoxiqiang/ffmpeg/`，内部通过下面的方式加载单库：

```java
System.loadLibrary("ffmpeg");
```

它提供版本查询、FFmpeg 命令执行、输出获取、日志回调、进度回调和取消操作：

```java
String version = FFmpeg.version();

FFmpeg.Result result = FFmpeg.executeWithOutput(new String[] {
    "-hide_banner", "-i", inputPath, "-c", "copy", outputPath
});
```

命令执行是同步的，应用中应放到工作线程运行。`FFmpeg.execute(...)` 的参数不需要
包含 `ffmpeg` 程序名。

`android/` 包含纯 Java 示例应用和 Android Library 模块，可用于验证调用或
生成包含 Java 包装层与 `libffmpeg.so` 的 AAR：

```bash
cd android
./gradlew -PffmpegAbis=arm64-v8a,x86_64 :ffmpeg:assembleRelease
```

AAR 输出位置：

```text
android/ffmpeg/build/outputs/aar/ffmpeg-release.aar
```

单次 Session 的回调和取消只作用于该任务。在工作线程中执行，Native 命令串行运行。
输出捕获会临时重定向整个进程的 stdout/stderr，最多保留 1 MiB。

```java
FFmpeg.Session session = FFmpeg.createSession(args);
session.setProgressCallback((key, value) -> android.util.Log.d(key, value));
FFmpeg.Result result = session.execute();
```

## 构建入口

| 脚本 | 用途 |
| --- | --- |
| `build.sh` | 统一入口，默认聚合为单个 `libffmpeg.so`，支持 android、aar、static 和 shared |
| `ffmpeg-android-maker-cmake.sh` | 兼容入口，等价于 `./build.sh --target=android` |
| `ffmpeg-android-maker-static.sh` | 只生成 FFmpeg 和外部依赖的静态库 |
| `ffmpeg-android-maker.sh` | 保留的原始兼容入口；生成多个 FFmpeg 动态库 |

下载源码、构建中间文件和最终输出分别位于 `sources/`、`build/`、`stats/` 和
`output/`。这些目录都是可重新生成的，不属于源码状态。

更多实现说明：

- [`docs/build-flow.md`](docs/build-flow.md)
- [`docs/cmake-redesign-plan.md`](docs/cmake-redesign-plan.md)
- [`docs/external-libraries.md`](docs/external-libraries.md)

## License

构建脚本沿用原项目的 MIT License，见 [`LICENSE.txt`](LICENSE.txt)。FFmpeg 和
外部库有各自的许可证要求；实际发布时应根据启用的组件和 FFmpeg 配置确认合规
方式。
