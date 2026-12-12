package com.haoxiqiang.ffmpeg.media3;

import android.opengl.EGL14;
import android.opengl.EGLConfig;
import android.opengl.EGLContext;
import android.opengl.EGLDisplay;
import android.opengl.EGLSurface;
import android.opengl.GLES20;
import android.view.Surface;

import androidx.media3.common.util.UnstableApi;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;

/** Playback-thread renderer. The player owns the Surface and the decoder owns the I420 buffers. */
@UnstableApi
final class YuvSurface {
    // Map window coordinates (Y up) to source coordinates (Y down), in clockwise quarter turns.
    private static final float[] ROTATIONS = {
            1, 0, 0, -1,    0, -1, -1, 0,    -1, 0, 0, 1,    0, 1, 1, 0
    };
    private static final String VERTEX =
            "attribute vec2 position; uniform mat2 rotation; varying vec2 uv;\n"
            + "void main() { gl_Position = vec4(position, 0., 1.);\n"
            + "  uv = 0.5 + 0.5 * (rotation * position); }";
    private static final String FRAGMENT =
            "varying vec2 uv; uniform vec2 chromaScale; uniform mat3 rgb; uniform vec3 bias;\n"
            + "uniform sampler2D planeY, planeU, planeV;\n"
            + "void main() { vec2 c = uv * chromaScale;\n"
            + "  vec3 yuv = vec3(texture2D(planeY, uv).r, texture2D(planeU, c).r,\n"
            + "                  texture2D(planeV, c).r);\n"
            + "  gl_FragColor = vec4(rgb * (yuv - bias), 1.); }";

    private final FloatBuffer quad = ByteBuffer.allocateDirect(8 * 4)
            .order(ByteOrder.nativeOrder()).asFloatBuffer();
    private final int[] textures = new int[3];
    private final int[] dimensions = new int[2];
    private final int[] status = new int[1];
    private EGLDisplay display = EGL14.EGL_NO_DISPLAY;
    private EGLContext context = EGL14.EGL_NO_CONTEXT;
    private EGLSurface window = EGL14.EGL_NO_SURFACE;
    private EGLConfig config;
    private Surface target;
    private int program, rotationLocation, scaleLocation, matrixLocation, biasLocation;
    private int textureWidth, textureHeight;
    private int lastRotation = -1;
    private int lastColor = -1;

    YuvSurface() {
        quad.put(new float[]{-1, -1, 1, -1, -1, 1, 1, 1});
        quad.flip();
    }

    void draw(Surface surface, ByteBuffer pixels, int width, int height, int rotation,
            int matrix, boolean fullRange) throws FfmpegDecoderException {
        int cw = width / 2 + width % 2;
        int ch = height / 2 + height % 2;
        if (width <= 0 || height <= 0 || pixels == null || !pixels.isDirect()
                || (long) width * height + 2L * cw * ch > pixels.capacity()
                || rotation < 0 || rotation > 270 || rotation % 90 != 0) {
            throw new FfmpegDecoderException("Invalid packed I420 frame");
        }
        try {
            if (surface == null || !surface.isValid()) {
                throw new FfmpegDecoderException("Invalid video Surface");
            }
            if (display == EGL14.EGL_NO_DISPLAY) initialize();
            if (target != surface) {
                if (window != EGL14.EGL_NO_SURFACE) {
                    require(EGL14.eglDestroySurface(display, window), "destroy window");
                }
                window = EGL14.eglCreateWindowSurface(display, config, surface,
                        new int[]{EGL14.EGL_NONE}, 0);
                require(window != EGL14.EGL_NO_SURFACE, "create window");
                target = surface;
            }

            // Media3 may share its playback thread with another EGL client.
            EGLContext old = EGL14.eglGetCurrentContext();
            boolean restore = !EGL14.EGL_NO_CONTEXT.equals(old);
            EGLDisplay previous = restore ? EGL14.eglGetCurrentDisplay() : display;
            EGLSurface draw = restore ? EGL14.eglGetCurrentSurface(EGL14.EGL_DRAW) : EGL14.EGL_NO_SURFACE;
            EGLSurface read = restore ? EGL14.eglGetCurrentSurface(EGL14.EGL_READ) : EGL14.EGL_NO_SURFACE;
            require(EGL14.eglMakeCurrent(display, window, window, context), "bind window");
            try {
                if (program == 0) setupProgram();
                require(EGL14.eglQuerySurface(display, window, EGL14.EGL_WIDTH, dimensions, 0)
                        && EGL14.eglQuerySurface(display, window, EGL14.EGL_HEIGHT, dimensions, 1),
                        "query window size");
                GLES20.glViewport(0, 0, dimensions[0], dimensions[1]);
                if (rotation != lastRotation) {
                    GLES20.glUniformMatrix2fv(rotationLocation, 1, false, ROTATIONS, rotation / 90 * 4);
                    lastRotation = rotation;
                }
                int color = (matrix == 1 ? 2 : 0) + (fullRange ? 1 : 0);
                if (color != lastColor) {
                    setColor(matrix == 1, fullRange);
                    lastColor = color;
                }
                upload(pixels, width, height, cw, ch);
                GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4);
                int error = GLES20.glGetError();
                if (error != GLES20.GL_NO_ERROR) {
                    throw new FfmpegDecoderException("I420 GL error 0x" + Integer.toHexString(error));
                }
                require(EGL14.eglSwapBuffers(display, window), "present frame");
            } finally {
                require(EGL14.eglMakeCurrent(previous, draw, read, old), "restore context");
            }
        } catch (FfmpegDecoderException e) {
            release();
            throw e;
        } catch (RuntimeException e) {
            release();
            throw new FfmpegDecoderException("GLES video presentation failed", e);
        }
    }

    private void initialize() throws FfmpegDecoderException {
        EGLDisplay d = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
        require(d != EGL14.EGL_NO_DISPLAY && EGL14.eglInitialize(d, null, 0, null, 0), "initialize");
        display = d;
        int[] attributes = {
                EGL14.EGL_SURFACE_TYPE, EGL14.EGL_WINDOW_BIT,
                EGL14.EGL_RENDERABLE_TYPE, EGL14.EGL_OPENGL_ES2_BIT,
                EGL14.EGL_RED_SIZE, 8, EGL14.EGL_GREEN_SIZE, 8, EGL14.EGL_BLUE_SIZE, 8,
                EGL14.EGL_NONE
        };
        EGLConfig[] configs = new EGLConfig[1];
        require(EGL14.eglChooseConfig(d, attributes, 0, configs, 0, 1, status, 0)
                && status[0] == 1, "choose config");
        config = configs[0];
        context = EGL14.eglCreateContext(d, config, EGL14.EGL_NO_CONTEXT,
                new int[]{EGL14.EGL_CONTEXT_CLIENT_VERSION, 2, EGL14.EGL_NONE}, 0);
        require(context != EGL14.EGL_NO_CONTEXT, "create context");
    }

    private static void require(boolean ok, String action) throws FfmpegDecoderException {
        if (!ok) throw new FfmpegDecoderException("EGL " + action + " failed: 0x"
                + Integer.toHexString(EGL14.eglGetError()));
    }

    private void attach(int type, String source) throws FfmpegDecoderException {
        int shader = GLES20.glCreateShader(type);
        try {
            GLES20.glShaderSource(shader, source);
            GLES20.glCompileShader(shader);
            GLES20.glGetShaderiv(shader, GLES20.GL_COMPILE_STATUS, status, 0);
            if (status[0] == 0) throw new FfmpegDecoderException(GLES20.glGetShaderInfoLog(shader));
            GLES20.glAttachShader(program, shader);
        } finally {
            GLES20.glDeleteShader(shader);
        }
    }

    private void setupProgram() throws FfmpegDecoderException {
        GLES20.glGetShaderPrecisionFormat(GLES20.GL_FRAGMENT_SHADER, GLES20.GL_HIGH_FLOAT,
                new int[2], 0, status, 0);
        String precision = status[0] > 0 ? "precision highp float;\n" : "precision mediump float;\n";
        program = GLES20.glCreateProgram();
        attach(GLES20.GL_VERTEX_SHADER, precision + VERTEX);
        attach(GLES20.GL_FRAGMENT_SHADER, precision + FRAGMENT);
        GLES20.glBindAttribLocation(program, 0, "position");
        GLES20.glLinkProgram(program);
        GLES20.glGetProgramiv(program, GLES20.GL_LINK_STATUS, status, 0);
        if (status[0] == 0) throw new FfmpegDecoderException(GLES20.glGetProgramInfoLog(program));
        GLES20.glUseProgram(program);
        GLES20.glVertexAttribPointer(0, 2, GLES20.GL_FLOAT, false, 0, quad);
        GLES20.glEnableVertexAttribArray(0);
        rotationLocation = GLES20.glGetUniformLocation(program, "rotation");
        scaleLocation = GLES20.glGetUniformLocation(program, "chromaScale");
        matrixLocation = GLES20.glGetUniformLocation(program, "rgb");
        biasLocation = GLES20.glGetUniformLocation(program, "bias");
        GLES20.glPixelStorei(GLES20.GL_UNPACK_ALIGNMENT, 1);
        GLES20.glGenTextures(3, textures, 0);
        String[] samplers = {"planeY", "planeU", "planeV"};
        for (int i = 0; i < 3; i++) {
            GLES20.glUniform1i(GLES20.glGetUniformLocation(program, samplers[i]), i);
            GLES20.glActiveTexture(GLES20.GL_TEXTURE0 + i);
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, textures[i]);
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_LINEAR);
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, GLES20.GL_TEXTURE_MAG_FILTER, GLES20.GL_LINEAR);
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE);
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE);
        }
    }

    private void setColor(boolean bt709, boolean full) {
        float kr = bt709 ? .2126f : .299f;
        float kb = bt709 ? .0722f : .114f;
        float kg = 1 - kr - kb;
        float y = full ? 1 : 255f / 219;
        float c = full ? 1 : 255f / 224;
        float blue = 2 * (1 - kb) * c;
        float red = 2 * (1 - kr) * c;
        GLES20.glUniform3f(biasLocation, full ? 0 : 16f / 255, 128f / 255, 128f / 255);
        GLES20.glUniformMatrix3fv(matrixLocation, 1, false, new float[]{
                y, y, y, 0, -blue * kb / kg, blue, red, -red * kr / kg, 0
        }, 0);
    }

    private void upload(ByteBuffer pixels, int width, int height, int cw, int ch) {
        boolean resize = width != textureWidth || height != textureHeight;
        if (resize) {
            GLES20.glUniform2f(scaleLocation, width / (2f * cw), height / (2f * ch));
            textureWidth = width;
            textureHeight = height;
        }
        int position = pixels.position();
        int limit = pixels.limit();
        try {
            pixels.clear();
            int offset = 0;
            for (int i = 0; i < 3; i++) {
                int w = i == 0 ? width : cw;
                int h = i == 0 ? height : ch;
                GLES20.glActiveTexture(GLES20.GL_TEXTURE0 + i);
                pixels.position(offset);
                if (resize) {
                    GLES20.glTexImage2D(GLES20.GL_TEXTURE_2D, 0, GLES20.GL_LUMINANCE,
                            w, h, 0, GLES20.GL_LUMINANCE, GLES20.GL_UNSIGNED_BYTE, pixels);
                } else {
                    GLES20.glTexSubImage2D(GLES20.GL_TEXTURE_2D, 0, 0, 0, w, h,
                            GLES20.GL_LUMINANCE, GLES20.GL_UNSIGNED_BYTE, pixels);
                }
                offset += w * h;
            }
        } finally {
            pixels.limit(limit);
            pixels.position(position);
        }
    }

    void release() {
        if (display == EGL14.EGL_NO_DISPLAY) return;
        if (context != EGL14.EGL_NO_CONTEXT && context.equals(EGL14.eglGetCurrentContext())) {
            EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE,
                    EGL14.EGL_NO_CONTEXT);
        }
        if (window != EGL14.EGL_NO_SURFACE) EGL14.eglDestroySurface(display, window);
        // The private, unshared context owns all program and texture objects.
        if (context != EGL14.EGL_NO_CONTEXT) EGL14.eglDestroyContext(display, context);
        EGL14.eglTerminate(display);
        display = EGL14.EGL_NO_DISPLAY;
        context = EGL14.EGL_NO_CONTEXT;
        window = EGL14.EGL_NO_SURFACE;
        config = null;
        target = null;
        program = textureWidth = textureHeight = 0;
        lastRotation = lastColor = -1;
    }
}
