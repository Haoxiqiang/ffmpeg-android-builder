# Documentation

This directory records how the build scripts are composed and how to maintain
the FFmpeg Android build matrix.

- `build-flow.md`: end-to-end script orchestration, exported variables, FFmpeg
  configure behavior, generated outputs, and text relocation checks.
- `external-libraries.md`: optional library flags, source versions, build
  systems, FFmpeg injection points, ABI-specific notes, and the checklist for
  adding a new library.

Start with `build-flow.md` when changing orchestration. Start with
`external-libraries.md` when changing library support.
