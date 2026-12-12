package com.haoxiqiang.ffmpegsample;

import android.accessibilityservice.AccessibilityService;
import android.app.Instrumentation;
import android.app.UiAutomation;
import android.content.ContentResolver;
import android.content.Intent;
import android.content.UriPermission;
import android.content.pm.PackageManager;
import android.os.Process;
import android.graphics.Rect;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.provider.DocumentsContract;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import com.haoxiqiang.ffmpeg.SafCommand;

import java.nio.ByteBuffer;
import java.util.concurrent.TimeUnit;

import static android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION;
import static android.content.Intent.FLAG_GRANT_WRITE_URI_PERMISSION;

/** AOSP DocumentsUI on an isolated emulator. The host owns the temporary directory. */
final class PickerRegression {
    private static final String UI = "com.android.documentsui";
    private static final String STORAGE = "com.android.externalstorage.documents";

    private final Instrumentation runner;
    private final UiAutomation ui;
    private final String folder;
    private PickerActivity screen;

    PickerRegression(Instrumentation runner, String folder) {
        check(folder != null && folder.matches("ff-[0-9a-f]{12}"), "Invalid picker directory");
        this.runner = runner;
        this.folder = folder;
        ui = runner.getUiAutomation();
        launch();
    }

    private void launch() {
        screen = (PickerActivity) runner.startActivitySync(
                new Intent(runner.getTargetContext(), PickerActivity.class)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    private Uri document(String suffix) {
        return DocumentsContract.buildDocumentUri(STORAGE, "primary:Download/" + folder + suffix);
    }

    private Intent pick(boolean create, boolean cancel) throws Exception {
        Intent intent = new Intent(create ? Intent.ACTION_CREATE_DOCUMENT : Intent.ACTION_OPEN_DOCUMENT)
                .setPackage(UI).setType("video/mp4").addCategory(Intent.CATEGORY_OPENABLE)
                .putExtra(DocumentsContract.EXTRA_INITIAL_URI, document(""))
                .putExtra(Intent.EXTRA_LOCAL_ONLY, true);
        if (create) intent.putExtra(Intent.EXTRA_TITLE, "output.mp4");
        runner.runOnMainSync(() -> screen.startActivityForResult(intent, 1));
        long deadline = SystemClock.elapsedRealtime() + 10000;
        while (SystemClock.elapsedRealtime() < deadline) {
            SystemClock.sleep(150);
            AccessibilityNodeInfo root = ui.getRootInActiveWindow();
            if (root == null || !UI.equals(root.getPackageName())) continue;
            // A folder listed in its parent is not the current directory.
            AccessibilityNodeInfo path = find(root, UI + ":id/dropdown_breadcrumb", null);
            if (path == null || find(path, "android:id/title", folder) == null) continue;
            if (cancel) {
                // Back first navigates to the parent directory on Android 8.
                for (int i = 0; i < 4; i++) {
                    AccessibilityNodeInfo active = ui.getRootInActiveWindow();
                    if (active == null || !UI.equals(active.getPackageName())) break;
                    check(ui.performGlobalAction(AccessibilityService.GLOBAL_ACTION_BACK), "Cannot cancel");
                    Intent response = screen.results.poll(750, TimeUnit.MILLISECONDS);
                    if (response != null) return response;
                }
            } else {
                AccessibilityNodeInfo node;
                if (create) {
                    AccessibilityNodeInfo save = find(root, UI + ":id/container_save", null);
                    if (save == null || find(save, "android:id/title", "output.mp4") == null) continue;
                    node = find(save, "android:id/button1", null);
                } else {
                    node = find(root, "android:id/title", "input.mp4");
                }
                if (node == null || !node.isEnabled()) continue;
                if (create) {
                    check(node.performAction(AccessibilityNodeInfo.ACTION_CLICK), "Cannot save document");
                } else {
                    // The file grid handles touch on the RecyclerView, not the label.
                    Rect bounds = new Rect();
                    node.getBoundsInScreen(bounds);
                    check(!bounds.isEmpty(), "Missing file bounds");
                    long at = SystemClock.uptimeMillis();
                    for (int action : new int[]{MotionEvent.ACTION_DOWN, MotionEvent.ACTION_UP}) {
                        MotionEvent event = MotionEvent.obtain(at, SystemClock.uptimeMillis(), action,
                                bounds.centerX(), bounds.centerY(), 0);
                        event.setSource(InputDevice.SOURCE_TOUCHSCREEN);
                        try {
                            check(ui.injectInputEvent(event, true), "Cannot select document");
                        } finally {
                            event.recycle();
                        }
                    }
                }
            }
            Intent result = screen.results.poll(5, TimeUnit.SECONDS);
            check(result != null, "Missing picker result " + intent.getAction() + " cancel=" + cancel);
            return result;
        }
        throw new AssertionError("Picker did not show test directory for " + intent.getAction());
    }

    private static AccessibilityNodeInfo find(AccessibilityNodeInfo root, String id, String text) {
        for (AccessibilityNodeInfo node : root.findAccessibilityNodeInfosByViewId(id)) {
            if (node.isVisibleToUser() && (text == null || text.equals(String.valueOf(node.getText())))) {
                return node;
            }
        }
        return null;
    }

    private static boolean persisted(ContentResolver resolver, Uri uri) {
        for (UriPermission grant : resolver.getPersistedUriPermissions()) {
            if (uri.equals(grant.getUri()) && grant.isReadPermission()) return true;
        }
        return false;
    }

    void run(Bundle result) throws Exception {
        ContentResolver resolver = runner.getTargetContext().getContentResolver();
        Uri input = document("/input.mp4");
        Uri output = document("/output.mp4");
        try {
            check(!hasAccess(input) && !hasAccess(output), "Pre-existing grant");
            check(pick(false, true).getBooleanExtra("cancelled", false), "Picker did not cancel");
            result.putInt("picker_cancel", 1);
            Intent opened = pick(false, false);
            int flags = FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION;
            check(input.equals(opened.getData()) && (opened.getFlags() & flags) == flags,
                    "Wrong input or missing read grant");
            int inputModes = modes(opened);
            int outputModes = 0;
            try {
                resolver.takePersistableUriPermission(input, FLAG_GRANT_READ_URI_PERMISSION);
                runner.runOnMainSync(screen::finishAndRemoveTask);
                runner.waitForIdleSync();
                launch();
                check(persisted(resolver, input), "Read grant lost after closing activity");
                result.putInt("picker_persisted", 1);
                Intent created = pick(true, false);
                check(output.equals(created.getData())
                        && (created.getFlags() & FLAG_GRANT_WRITE_URI_PERMISSION) != 0,
                        "Wrong output or missing write grant");
                outputModes = modes(created);
                result.putInt("picker_grants", 2);
                SafCommand command = new SafCommand(screen, new String[]{
                        "-i", input.toString(), "-c", "copy", "-f", "mp4", output.toString()});
                check(command.execute().exitCode == 0, "Picker remux failed");
                MediaExtractor reader = new MediaExtractor();
                try {
                    reader.setDataSource(screen, output, null);
                    check(reader.getTrackCount() == 1 && "video/avc".equals(
                            reader.getTrackFormat(0).getString(MediaFormat.KEY_MIME)), "Wrong track");
                    reader.selectTrack(0);
                    ByteBuffer buffer = ByteBuffer.allocateDirect(4096);
                    int samples = 0;
                    while (reader.getSampleTrackIndex() >= 0) {
                        check(reader.readSampleData(buffer, 0) > 0, "Unreadable sample");
                        samples++;
                        buffer.clear();
                        if (!reader.advance()) break;
                    }
                    check(samples == 10, "Wrong AVC sample count");
                    result.putInt("picker_samples", samples);
                } finally {
                    reader.release();
                }
            } finally {
                // Android 8 may keep the other persistable modes after activity teardown.
                try {
                    resolver.releasePersistableUriPermission(input, inputModes);
                } finally {
                    if (outputModes != 0) resolver.releasePersistableUriPermission(output, outputModes);
                }
            }
        } finally {
            runner.runOnMainSync(screen::finishAndRemoveTask);
        }
        long deadline = SystemClock.elapsedRealtime() + 3000;
        while ((hasAccess(input) || hasAccess(output)) && SystemClock.elapsedRealtime() < deadline) {
            SystemClock.sleep(50);
        }
        check(!persisted(resolver, input) && !hasAccess(input) && !hasAccess(output), "URI grant leaked");
        result.putInt("picker_released", 1);
    }

    private static int modes(Intent data) {
        return data.getFlags() & (FLAG_GRANT_READ_URI_PERMISSION | FLAG_GRANT_WRITE_URI_PERMISSION);
    }

    private boolean hasAccess(Uri uri) {
        for (int mode : new int[]{FLAG_GRANT_READ_URI_PERMISSION, FLAG_GRANT_WRITE_URI_PERMISSION}) {
            if (runner.getTargetContext().checkUriPermission(uri, Process.myPid(), Process.myUid(), mode)
                    == PackageManager.PERMISSION_GRANTED) return true;
        }
        return false;
    }

    private static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }
}
