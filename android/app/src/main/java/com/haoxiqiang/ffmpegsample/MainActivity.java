package com.haoxiqiang.ffmpegsample;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.haoxiqiang.ffmpeg.FFmpeg;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final int COLOR_BACKGROUND = 0xFFF7F8F6;
    private static final int COLOR_PANEL = 0xFFFFFFFF;
    private static final int COLOR_TEXT = 0xFF18211F;
    private static final int COLOR_MUTED = 0xFF65716D;
    private static final int COLOR_BORDER = 0xFFD8E0DC;
    private static final int COLOR_PRIMARY = 0xFF236B58;
    private static final int COLOR_PRIMARY_PRESSED = 0xFF1B5546;
    private static final int COLOR_WARNING = 0xFF8A5A00;
    private static final int COLOR_SUCCESS = 0xFF1F7A4F;
    private static final int COLOR_ERROR = 0xFFB42318;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService executorService = Executors.newSingleThreadExecutor();
    private final StringBuilder logBuffer = new StringBuilder();

    private EditText commandInput;
    private TextView statusView;
    private TextView versionView;
    private TextView outputView;
    private ScrollView outputScrollView;
    private HorizontalScrollView outputHorizontalScrollView;
    private Button runButton;
    private Button copyButton;
    private boolean running;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(createContentView());
        FFmpeg.setLogCallback((level, message) -> {
            if (level <= 24 && message != null && !message.trim().isEmpty()) {
                mainHandler.post(() -> appendLog("native: " + shorten(message.trim())));
            }
        });
        FFmpeg.setProgressCallback((key, value) -> {
            if ("out_time".equals(key) || "progress".equals(key)) {
                mainHandler.post(() -> setStatus(key + "=" + value, COLOR_WARNING));
            }
        });
        showVersion();
        appendLog("Ready");
        if (!"cloak-remux-min".equals(BuildConfig.FFMPEG_PROFILE)) prepareSampleMedia();
    }

    @Override
    protected void onDestroy() {
        FFmpeg.setLogCallback(null);
        FFmpeg.setProgressCallback(null);
        executorService.shutdownNow();
        super.onDestroy();
    }

    private View createContentView() {
        ScrollView scrollView = new ScrollView(this);
        scrollView.setFillViewport(true);
        scrollView.setBackgroundColor(COLOR_BACKGROUND);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(18), dp(16), dp(18), dp(18));
        scrollView.addView(root, new ScrollView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        TextView titleView = new TextView(this);
        titleView.setText("FFmpeg Android Sample");
        titleView.setTextColor(COLOR_TEXT);
        titleView.setTextSize(24);
        titleView.setTypeface(Typeface.DEFAULT_BOLD);
        root.addView(titleView, matchWrap());

        TextView subtitleView = new TextView(this);
        subtitleView.setText("libffmpeg.so");
        subtitleView.setTextColor(COLOR_MUTED);
        subtitleView.setTextSize(14);
        root.addView(subtitleView, withTopMargin(matchWrap(), 4));

        LinearLayout statusPanel = panel();
        statusPanel.setOrientation(LinearLayout.VERTICAL);
        root.addView(statusPanel, withTopMargin(matchWrap(), 16));

        statusView = label("Idle", COLOR_SUCCESS, 13, true);
        versionView = label("", COLOR_TEXT, 15, false);
        statusPanel.addView(statusView, matchWrap());
        statusPanel.addView(versionView, withTopMargin(matchWrap(), 8));

        Button playerButton = primaryButton("Media3 FFmpeg Player");
        playerButton.setOnClickListener(view ->
                startActivity(new Intent(this, Media3PlayerActivity.class)));
        root.addView(playerButton, withTopMargin(matchWrap(), 12));

        LinearLayout commandPanel = panel();
        commandPanel.setOrientation(LinearLayout.VERTICAL);
        root.addView(commandPanel, withTopMargin(matchWrap(), 12));

        TextView commandTitle = label("Command", COLOR_TEXT, 16, true);
        commandPanel.addView(commandTitle, matchWrap());

        commandInput = new EditText(this);
        commandInput.setSingleLine(false);
        commandInput.setMinLines(2);
        commandInput.setGravity(Gravity.TOP | Gravity.START);
        commandInput.setText("-version");
        commandInput.setTextColor(COLOR_TEXT);
        commandInput.setTextSize(15);
        commandInput.setTypeface(Typeface.MONOSPACE);
        commandInput.setPadding(dp(12), dp(10), dp(12), dp(10));
        commandInput.setBackground(box(8, COLOR_BACKGROUND, COLOR_BORDER));
        commandPanel.addView(commandInput, withTopMargin(matchWrap(), 10));

        commandPanel.addView(presetRow(), withTopMargin(matchWrap(), 10));

        LinearLayout actionRow = new LinearLayout(this);
        actionRow.setOrientation(LinearLayout.HORIZONTAL);
        actionRow.setGravity(Gravity.CENTER_VERTICAL);
        commandPanel.addView(actionRow, withTopMargin(matchWrap(), 12));

        runButton = primaryButton("Run");
        runButton.setOnClickListener(view -> runCommand());
        actionRow.addView(runButton, weightedButton());

        Button clearButton = secondaryButton("Clear");
        clearButton.setOnClickListener(view -> clearLog());
        actionRow.addView(clearButton, withLeftMargin(weightedButton(), 8));

        copyButton = secondaryButton("Copy");
        copyButton.setOnClickListener(view -> copyLog());
        actionRow.addView(copyButton, withLeftMargin(weightedButton(), 8));

        LinearLayout outputPanel = panel();
        outputPanel.setOrientation(LinearLayout.VERTICAL);
        root.addView(outputPanel, withTopMargin(matchWrap(), 12));

        TextView outputTitle = label("Output", COLOR_TEXT, 16, true);
        outputPanel.addView(outputTitle, matchWrap());

        outputView = new TextView(this);
        outputView.setTextSize(13);
        outputView.setTypeface(Typeface.MONOSPACE);
        outputView.setTextIsSelectable(true);
        outputView.setMinLines(12);
        outputView.setPadding(dp(12), dp(10), dp(12), dp(10));
        outputView.setTextColor(0xFFE8F0ED);

        outputHorizontalScrollView = new HorizontalScrollView(this);
        outputHorizontalScrollView.setFillViewport(true);
        outputHorizontalScrollView.setHorizontalScrollBarEnabled(true);
        outputHorizontalScrollView.addView(outputView, new HorizontalScrollView.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        outputScrollView = new ScrollView(this);
        outputScrollView.setFillViewport(true);
        outputScrollView.setVerticalScrollBarEnabled(true);
        outputScrollView.setNestedScrollingEnabled(true);
        outputScrollView.setBackground(box(8, 0xFF101817, 0xFF101817));
        outputScrollView.addView(outputHorizontalScrollView, new ScrollView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        LinearLayout.LayoutParams outputParams = withTopMargin(matchWrap(), 10);
        outputParams.height = dp(360);
        outputPanel.addView(outputScrollView, outputParams);

        return scrollView;
    }

    private LinearLayout presetRow() {
        HorizontalScrollView scroller = new HorizontalScrollView(this);
        scroller.setHorizontalScrollBarEnabled(false);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        scroller.addView(row, new HorizontalScrollView.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        addPreset(row, "Version", "-version");
        addPreset(row, "Formats", "-hide_banner -formats");
        addPreset(row, "Codecs", "-hide_banner -codecs");
        addPreset(row, "Filters", "-hide_banner -filters");
        addOpusPreset(row, "WebM Opus → AAC", false);
        addOpusPreset(row, "MKV → MP4", true);
        if (!"cloak-remux-min".equals(BuildConfig.FFMPEG_PROFILE)) {
            addSamplePreset(row, "Probe WAV", false);
            addSamplePreset(row, "Transcode WAV", true);
        }

        LinearLayout wrapper = new LinearLayout(this);
        wrapper.addView(scroller, matchWrap());
        return wrapper;
    }

    private void addPreset(LinearLayout row, String title, String command) {
        Button button = secondaryButton(title);
        button.setOnClickListener(view -> commandInput.setText(command));
        row.addView(button, withRightMargin(wrapWrap(), 8));
    }

    private void addOpusPreset(LinearLayout row, String title, boolean video) {
        Button button = secondaryButton(title);
        button.setOnClickListener(view -> {
            if (running) return;
            try {
                commandInput.setText(SampleMedia.joinCommand(SampleMedia.opusArgs(this, video)));
            } catch (IOException exception) {
                setStatus("Sample error", COLOR_ERROR);
                appendLog("Sample media error: " + exception.getMessage());
            }
        });
        row.addView(button, withRightMargin(wrapWrap(), 8));
    }

    private void addSamplePreset(LinearLayout row, String title, boolean transcode) {
        Button button = secondaryButton(title);
        button.setOnClickListener(view -> {
            try {
                String command = transcode
                        ? SampleMedia.transcodeCommand(this)
                        : SampleMedia.probeCommand(this);
                commandInput.setText(command);
                appendLog("Sample input: " + SampleMedia.inputWav(this).getAbsolutePath());
                if (transcode) {
                    appendLog("Sample output: " + SampleMedia.outputWav(this).getAbsolutePath());
                }
            } catch (IOException exception) {
                setStatus("Sample error", COLOR_ERROR);
                appendLog("Sample media error: " + exception.getMessage());
            }
        });
        row.addView(button, withRightMargin(wrapWrap(), 8));
    }

    private void showVersion() {
        versionView.setText("FFmpeg " + FFmpeg.version());
    }

    private void prepareSampleMedia() {
        executorService.execute(() -> {
            try {
                File input = SampleMedia.ensureInputWav(this);
                mainHandler.post(() -> appendLog("Sample media ready: " + input.getAbsolutePath()));
            } catch (IOException exception) {
                mainHandler.post(() -> {
                    setStatus("Sample error", COLOR_ERROR);
                    appendLog("Sample media error: " + exception.getMessage());
                });
            }
        });
    }

    private void runCommand() {
        if (running) {
            return;
        }

        final String commandText = commandInput.getText().toString().trim();
        final String[] args;
        try {
            args = parseCommand(commandText);
        } catch (IllegalArgumentException exception) {
            setStatus("Invalid command", COLOR_ERROR);
            appendLog("Parse error: " + exception.getMessage());
            return;
        }

        if (args.length == 0) {
            setStatus("Empty command", COLOR_WARNING);
            appendLog("No arguments to execute");
            return;
        }

        setRunning(true);
        appendLog("$ ffmpeg " + commandText);
        final long startedAt = System.currentTimeMillis();

        executorService.execute(() -> {
            final FFmpeg.Result result = FFmpeg.executeWithOutput(args);
            final long elapsedMs = System.currentTimeMillis() - startedAt;
            mainHandler.post(() -> {
                setRunning(false);
                int color = result.exitCode == 0 ? COLOR_SUCCESS : COLOR_ERROR;
                setStatus("Exit " + result.exitCode, color);
                if (!result.output.isEmpty()) {
                    appendLog(result.output.trim());
                } else {
                    appendLog("(no FFmpeg output captured)");
                }
                appendLog(String.format(Locale.US, "Result: %d  Time: %.2fs",
                        result.exitCode, elapsedMs / 1000.0));
            });
        });
    }

    private String[] parseCommand(String commandText) {
        List<String> args = new ArrayList<>();
        StringBuilder current = new StringBuilder();
        boolean inSingleQuote = false;
        boolean inDoubleQuote = false;
        boolean escaping = false;

        for (int index = 0; index < commandText.length(); index++) {
            char value = commandText.charAt(index);

            if (escaping) {
                current.append(value);
                escaping = false;
                continue;
            }

            if (value == '\\' && !inSingleQuote) {
                escaping = true;
                continue;
            }

            if (value == '\'' && !inDoubleQuote) {
                inSingleQuote = !inSingleQuote;
                continue;
            }

            if (value == '"' && !inSingleQuote) {
                inDoubleQuote = !inDoubleQuote;
                continue;
            }

            if (Character.isWhitespace(value) && !inSingleQuote && !inDoubleQuote) {
                if (current.length() > 0) {
                    args.add(current.toString());
                    current.setLength(0);
                }
                continue;
            }

            current.append(value);
        }

        if (escaping) {
            current.append('\\');
        }

        if (inSingleQuote || inDoubleQuote) {
            throw new IllegalArgumentException("quote is not closed");
        }

        if (current.length() > 0) {
            args.add(current.toString());
        }

        if (!args.isEmpty() && args.get(0).startsWith("ffmpeg")) {
            throw new IllegalArgumentException("omit the ffmpeg program name");
        }

        return args.toArray(new String[0]);
    }

    private void setRunning(boolean value) {
        running = value;
        runButton.setEnabled(!value);
        commandInput.setEnabled(!value);
        setStatus(value ? "Running" : "Idle", value ? COLOR_WARNING : COLOR_SUCCESS);
    }

    private void setStatus(String text, int color) {
        statusView.setText(text);
        statusView.setTextColor(color);
    }

    private void appendLog(String text) {
        if (logBuffer.length() > 0) {
            logBuffer.append('\n');
        }
        logBuffer.append(text);
        outputView.setText(logBuffer.toString());
        copyButton.setEnabled(logBuffer.length() > 0);
        outputScrollView.post(() -> {
            outputScrollView.fullScroll(View.FOCUS_DOWN);
            outputHorizontalScrollView.fullScroll(View.FOCUS_LEFT);
        });
    }

    private void clearLog() {
        logBuffer.setLength(0);
        outputView.setText("");
        copyButton.setEnabled(false);
        setStatus("Idle", COLOR_SUCCESS);
    }

    private void copyLog() {
        ClipboardManager clipboardManager = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (clipboardManager == null || logBuffer.length() == 0) {
            return;
        }
        clipboardManager.setPrimaryClip(ClipData.newPlainText("FFmpeg sample output", logBuffer.toString()));
        setStatus("Copied", COLOR_SUCCESS);
    }

    private String shorten(String value) {
        if (value.length() <= 240) {
            return value;
        }
        return value.substring(0, 240);
    }

    private LinearLayout panel() {
        LinearLayout layout = new LinearLayout(this);
        layout.setPadding(dp(14), dp(14), dp(14), dp(14));
        layout.setBackground(box(8, COLOR_PANEL, COLOR_BORDER));
        return layout;
    }

    private TextView label(String text, int color, int textSize, boolean bold) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextColor(color);
        view.setTextSize(textSize);
        view.setIncludeFontPadding(true);
        if (bold) {
            view.setTypeface(Typeface.DEFAULT_BOLD);
        }
        return view;
    }

    private Button primaryButton(String text) {
        Button button = baseButton(text);
        button.setTextColor(0xFFFFFFFF);
        button.setBackground(box(8, COLOR_PRIMARY, COLOR_PRIMARY_PRESSED));
        return button;
    }

    private Button secondaryButton(String text) {
        Button button = baseButton(text);
        button.setTextColor(COLOR_TEXT);
        button.setBackground(box(8, 0xFFF1F5F3, COLOR_BORDER));
        return button;
    }

    private Button baseButton(String text) {
        Button button = new Button(this);
        button.setText(text);
        button.setAllCaps(false);
        button.setMinHeight(dp(44));
        button.setMinimumHeight(dp(44));
        button.setPadding(dp(12), 0, dp(12), 0);
        return button;
    }

    private GradientDrawable box(int radius, int fillColor, int strokeColor) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(fillColor);
        drawable.setCornerRadius(dp(radius));
        drawable.setStroke(dp(1), strokeColor);
        return drawable;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        );
    }

    private LinearLayout.LayoutParams wrapWrap() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        );
    }

    private LinearLayout.LayoutParams weightedButton() {
        return new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.0f);
    }

    private LinearLayout.LayoutParams withTopMargin(LinearLayout.LayoutParams params, int topDp) {
        params.topMargin = dp(topDp);
        return params;
    }

    private LinearLayout.LayoutParams withLeftMargin(LinearLayout.LayoutParams params, int leftDp) {
        params.leftMargin = dp(leftDp);
        return params;
    }

    private LinearLayout.LayoutParams withRightMargin(LinearLayout.LayoutParams params, int rightDp) {
        params.rightMargin = dp(rightDp);
        return params;
    }

    private int dp(int value) {
        return (int) (value * getResources().getDisplayMetrics().density + 0.5f);
    }
}
