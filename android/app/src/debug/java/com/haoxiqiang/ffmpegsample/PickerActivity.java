package com.haoxiqiang.ffmpegsample;

import android.app.Activity;
import android.content.Intent;

import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;

/** Debug-only recipient of grants from the system picker. */
public final class PickerActivity extends Activity {
    public final BlockingQueue<Intent> results = new LinkedBlockingQueue<>();

    @Override protected void onActivityResult(int request, int code, Intent data) {
        if (code == RESULT_OK && data != null) results.add(data);
        else results.add(new Intent().putExtra("cancelled", code == RESULT_CANCELED));
    }
}
