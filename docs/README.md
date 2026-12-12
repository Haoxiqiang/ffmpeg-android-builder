# FFmpeg Android 文档

[中文快速开始](../README.md) · [English quick start](../README_EN.md)

| 我要做什么 | 参考文档 |
| --- | --- |
| 运行回归、继续中断的任务、检查优化进度 | [验收指南](acceptance.md) · [优化 TODO](roadmap.md#todo) · [测量记录](roadmap.md#jni-校准进度) |
| 选择 ABI、控制并行度、清理缓存或排查重编译 | [构建与缓存](build-flow.md) |
| 添加编解码库、更新版本或检查源码摘要 | [外部库](external-libraries.md) |
| 生成分 ABI 的 AAR、发布到本地 Maven、运行设备测试 | [Android SDK 和示例](../android/README.md) |
| 用 ExoPlayer 播放视频、切换软硬解码 | [Media3 扩展](../android/ffmpeg-media3/README.md) |
| 检查缓存占用、对比 ARM64 汇编和链接优化 | [构建与设备基准测试](performance.md) |
| 设置 SDK 版本、生成 Maven 包和许可证清单 | [发布指南](release.md) |
| 比较不同配置的体积、查看回归结果 | [FFmpeg 9.1 升级记录](ffmpeg-9.1.md) |

## 设计与迁移记录

[CMake 单库设计](cmake-redesign-plan.md) · [Cloak 迁移方案](cloak-integration-plan.md) · [Cloak 交接记录](cloak-agent-handoff.md)

这些记录保留了当时的设计取舍。当前构建参数以 `./build.sh --help` 和[构建指南](build-flow.md)为准。
