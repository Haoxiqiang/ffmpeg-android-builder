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
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a,x86_64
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
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a -android=24

# 启用外部库；它们也会被聚合进 libffmpeg.so
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --enable-libopus

# 构建所有支持的非 GPL 外部库
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a -all-free

# 指定 FFmpeg 版本
./ffmpeg-android-maker-cmake.sh -abis=arm64-v8a --source-tar=8.1.2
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

可以把 `output/android/` 下需要的 ABI 目录复制到应用的 `jniLibs`：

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

`sample-java/` 包含纯 Java 示例应用和 Android Library 模块，可用于验证调用或
生成包含 Java 包装层与 `libffmpeg.so` 的 AAR：

```bash
cd sample-java
./gradlew -PffmpegAbis=arm64-v8a,x86_64 :ffmpeg:assembleRelease
```

AAR 输出位置：

```text
sample-java/ffmpeg/build/outputs/aar/ffmpeg-release.aar
```

## 构建入口

| 脚本 | 用途 |
| --- | --- |
| `ffmpeg-android-maker-cmake.sh` | 推荐入口；静态编译后聚合为单个 `libffmpeg.so` |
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
