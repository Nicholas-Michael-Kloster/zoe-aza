package com.zoe.aza.terminal;

import android.Manifest;
import android.app.Activity;
import android.app.ActivityManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Insets;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.PowerManager;
import android.os.StatFs;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;
import android.provider.OpenableColumns;
import android.util.Base64;
import android.view.Display;
import android.view.DisplayCutout;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {

    private static final String APP_VERSION = "2.5.0";
    private static final String LIVE_URL = "http://127.0.0.1:8765/";
    private static final String HEALTH_URL = "http://127.0.0.1:8765/api/health";
    private static final String UPLOAD_IMAGE_URL = "http://127.0.0.1:8765/api/uploads/image";
    private static final String OFFLINE_URL = "https://zoe.local/?offline_apk=1";
    private static final int BG_COLOR = 0xFF070A0F;
    private static final int PROBE_TIMEOUT_MS = 1200;
    private static final int UPLOAD_CONNECT_TIMEOUT_MS = 1500;
    private static final int UPLOAD_READ_TIMEOUT_MS = 15000;
    private static final int MAX_IMAGE_BYTES = 10 * 1024 * 1024;
    private static final int REQ_RECORD_AUDIO = 1001;

    private static final String PREFS_OFFLINE_SYNC = "aza_offline_sync";
    private static final String KEY_OFFLINE_POEMS = "aza_offline_poems_v1";
    private static final String KEY_OFFLINE_NOTES = "aza_offline_notes_v1";
    private static final String KEY_LAST_SELFTEST = "aza_last_selftest_v1";
    private static final String KEY_SELFTEST_PROBE = "aza_selftest_probe_v1";

    private static final Set<String> ALLOWED_TABS = new HashSet<String>(
            Arrays.asList("chat", "atelier", "lab", "breadth", "notes", "resonance", "flow")
    );
    private static final Set<String> ALLOWED_MODES = new HashSet<String>(
            Arrays.asList("terminal", "antigravity", "zoe", "ablation")
    );

    private FrameLayout rootLayout;
    private WebView webView;
    private ExecutorService executor;
    private volatile boolean offlineMode = false;
    private volatile boolean pageLoaded = false;
    private volatile String pendingInitialRoute = null;
    private volatile String pendingRouteDispatch = null;
    private String pendingShareJson = null;
    private PermissionRequest pendingPermissionRequest = null;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        executor = Executors.newFixedThreadPool(2);

        rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(BG_COLOR);

        configureWindowAndInsets(rootLayout);

        webView = new WebView(this);
        webView.setBackgroundColor(BG_COLOR);
        webView.setLayerType(View.LAYER_TYPE_HARDWARE, null);
        rootLayout.addView(
                webView,
                new FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT
                )
        );

        configureWebView(webView);

        setContentView(rootLayout);
        rootLayout.requestApplyInsets();

        handleIncomingIntent(getIntent(), false);
        probeAndBoot();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIncomingIntent(intent, true);
    }

    private void handleIncomingIntent(Intent intent, boolean isNewIntent) {
        if (intent == null) {
            return;
        }

        String extractedRoute = extractWhitelistedRoute(intent);
        String action = intent.getAction();
        String type = intent.getType();

        if (Intent.ACTION_SEND.equals(action) && type != null) {
            String lowerType = type.toLowerCase(Locale.US);
            if ("text/plain".equals(lowerType) || lowerType.startsWith("text/")) {
                handleSharedTextIntent(intent, isNewIntent);
                return;
            }
            if (lowerType.startsWith("image/")) {
                handleSharedImageIntent(intent);
                if (extractedRoute != null) {
                    applyRoute(extractedRoute, isNewIntent);
                }
                return;
            }
        }

        if (extractedRoute != null) {
            applyRoute(extractedRoute, isNewIntent);
        }
    }

    private void applyRoute(String route, boolean isNewIntent) {
        if (route == null || route.isEmpty()) {
            return;
        }
        if (!isNewIntent) {
            pendingInitialRoute = route;
            return;
        }
        if (pageLoaded) {
            dispatchRouteIntentToWebView(route);
        } else {
            pendingInitialRoute = route;
            pendingRouteDispatch = route;
        }
    }

    private static String extractWhitelistedRoute(Intent intent) {
        if (intent == null) {
            return null;
        }

        String tab = null;
        String mode = null;

        String extraRoute = intent.getStringExtra("aza_route");
        if (extraRoute != null && !extraRoute.trim().isEmpty()) {
            String normalized = extraRoute.trim();
            if (!normalized.startsWith("?")) {
                normalized = "?" + normalized;
            }
            Uri parsed = Uri.parse("https://zoe.local/" + normalized);
            tab = sanitizeQueryValue(parsed.getQueryParameter("tab"), ALLOWED_TABS);
            mode = sanitizeQueryValue(parsed.getQueryParameter("mode"), ALLOWED_MODES);
        }

        if (tab == null && mode == null) {
            Uri data = intent.getData();
            if (data != null
                    && "zoe".equalsIgnoreCase(data.getScheme())
                    && "aza".equalsIgnoreCase(data.getHost())) {
                tab = sanitizeQueryValue(data.getQueryParameter("tab"), ALLOWED_TABS);
                mode = sanitizeQueryValue(data.getQueryParameter("mode"), ALLOWED_MODES);
            }
        }

        if (mode != null && tab != null) {
            return "?mode=" + mode + "&tab=" + tab;
        }
        if (tab != null) {
            return "?tab=" + tab;
        }
        if (mode != null) {
            return "?mode=" + mode;
        }
        return null;
    }

    private static String sanitizeQueryValue(String value, Set<String> allowed) {
        if (value == null) {
            return null;
        }
        String clean = value.trim().toLowerCase(Locale.US);
        return allowed.contains(clean) ? clean : null;
    }

    private void handleSharedTextIntent(Intent intent, boolean isNewIntent) {
        String sharedText = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (sharedText == null || sharedText.trim().isEmpty()) {
            return;
        }
        String subject = intent.getStringExtra(Intent.EXTRA_SUBJECT);

        try {
            JSONObject obj = new JSONObject();
            obj.put("kind", "text");
            obj.put("text", sharedText);
            obj.put("subject", subject != null ? subject : "");
            obj.put("ts", System.currentTimeMillis());
            setPendingShareJson(obj.toString());
        } catch (JSONException ignored) {
            return;
        }

        String route = "?tab=resonance";
        if (!isNewIntent) {
            pendingInitialRoute = route;
        } else if (pageLoaded) {
            dispatchRouteIntentToWebView(route);
            dispatchSharePendingToWebView();
        } else {
            pendingInitialRoute = route;
            pendingRouteDispatch = route;
        }
    }

    @SuppressWarnings("deprecation")
    private void handleSharedImageIntent(Intent intent) {
        Uri streamUri = intent.getParcelableExtra(Intent.EXTRA_STREAM);
        if (streamUri == null) {
            ClipData clip = intent.getClipData();
            if (clip != null && clip.getItemCount() > 0) {
                streamUri = clip.getItemAt(0).getUri();
            }
        }
        if (streamUri == null || executor == null) {
            return;
        }
        final Uri targetUri = streamUri;
        executor.execute(new Runnable() {
            @Override
            public void run() {
                uploadSharedImage(targetUri);
            }
        });
    }

    private void uploadSharedImage(Uri streamUri) {
        String displayName = queryDisplayName(streamUri);
        String rawMime = null;
        try {
            rawMime = getContentResolver().getType(streamUri);
        } catch (Exception ignored) {
        }

        byte[] rawBytes;
        try {
            rawBytes = readUriBytesCapped(streamUri, MAX_IMAGE_BYTES);
        } catch (ImageTooLargeException tooLarge) {
            final String msg = "Shared image exceeds 10 MiB limit";
            recordImageError(msg);
            showToastOnUiThread(msg, Toast.LENGTH_SHORT);
            dispatchSharePendingToWebView();
            return;
        } catch (IOException ioErr) {
            final String msg = "Unable to read shared image";
            recordImageError(msg);
            showToastOnUiThread(msg, Toast.LENGTH_SHORT);
            dispatchSharePendingToWebView();
            return;
        }

        if (rawBytes == null || rawBytes.length == 0) {
            final String msg = "Shared image is empty";
            recordImageError(msg);
            showToastOnUiThread(msg, Toast.LENGTH_SHORT);
            dispatchSharePendingToWebView();
            return;
        }

        String encoded = Base64.encodeToString(rawBytes, Base64.NO_WRAP);
        rawBytes = null;

        byte[] payloadBytes;
        try {
            JSONObject reqJson = new JSONObject();
            reqJson.put("filename", displayName);
            reqJson.put("data_base64", encoded);
            if (isConcreteImageMime(rawMime)) {
                reqJson.put("mime_type", rawMime.trim().toLowerCase(Locale.US));
            }
            payloadBytes = reqJson.toString().getBytes(StandardCharsets.UTF_8);
        } catch (JSONException e) {
            final String msg = "Failed to encode shared image";
            recordImageError(msg);
            showToastOnUiThread(msg, Toast.LENGTH_SHORT);
            dispatchSharePendingToWebView();
            return;
        }

        HttpURLConnection conn = null;
        try {
            URL url = new URL(UPLOAD_IMAGE_URL);
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setFixedLengthStreamingMode(payloadBytes.length);
            conn.setConnectTimeout(UPLOAD_CONNECT_TIMEOUT_MS);
            conn.setReadTimeout(UPLOAD_READ_TIMEOUT_MS);
            conn.setUseCaches(false);
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");

            try (OutputStream out = conn.getOutputStream()) {
                out.write(payloadBytes);
                out.flush();
            }

            int code = conn.getResponseCode();
            InputStream respStream = (code >= 200 && code < 300)
                    ? conn.getInputStream()
                    : conn.getErrorStream();
            String respText = readStreamUtf8(respStream);

            if (code == 200 || code == 201) {
                JSONObject respJson = new JSONObject(respText);
                String uploadedFilename = respJson.optString("filename", displayName);
                String uploadedPath = respJson.optString("path", "");
                long sizeBytes = respJson.optLong("size_bytes", 0L);

                JSONObject pendingObj = new JSONObject();
                pendingObj.put("kind", "image");
                pendingObj.put("ok", true);
                pendingObj.put("filename", uploadedFilename);
                pendingObj.put("path", uploadedPath);
                pendingObj.put("size_bytes", sizeBytes);
                pendingObj.put("ts", System.currentTimeMillis());
                setPendingShareJson(pendingObj.toString());

                showToastOnUiThread("Uploaded to " + uploadedPath, Toast.LENGTH_SHORT);
                dispatchSharePendingToWebView();
            } else {
                final String msg = "VM offline — start Linux VM to upload shared image";
                recordImageError(msg);
                showToastOnUiThread(msg, Toast.LENGTH_SHORT);
                dispatchSharePendingToWebView();
            }
        } catch (IOException | JSONException err) {
            final String msg = "VM offline — start Linux VM to upload shared image";
            recordImageError(msg);
            showToastOnUiThread(msg, Toast.LENGTH_SHORT);
            dispatchSharePendingToWebView();
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    private String queryDisplayName(Uri uri) {
        String fallback = "shared-image.jpg";
        if (uri == null) {
            return fallback;
        }
        Cursor cursor = null;
        try {
            cursor = getContentResolver().query(
                    uri,
                    new String[]{OpenableColumns.DISPLAY_NAME},
                    null,
                    null,
                    null
            );
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    String name = cursor.getString(idx);
                    if (name != null && !name.trim().isEmpty()) {
                        return name.trim();
                    }
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (cursor != null) {
                cursor.close();
            }
        }
        String lastSeg = uri.getLastPathSegment();
        if (lastSeg != null && !lastSeg.trim().isEmpty()) {
            int slash = lastSeg.lastIndexOf('/');
            String tail = slash >= 0 ? lastSeg.substring(slash + 1) : lastSeg;
            if (!tail.trim().isEmpty()) {
                return tail.trim();
            }
        }
        return fallback;
    }

    private static boolean isConcreteImageMime(String rawMime) {
        if (rawMime == null) {
            return false;
        }
        String norm = rawMime.trim().toLowerCase(Locale.US);
        return norm.startsWith("image/")
                && !"image/*".equals(norm)
                && !"application/octet-stream".equals(norm);
    }

    private byte[] readUriBytesCapped(Uri uri, int maxBytes) throws IOException, ImageTooLargeException {
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            if (in == null) {
                throw new IOException("Null input stream");
            }
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int total = 0;
            int read;
            while ((read = in.read(buf)) != -1) {
                total += read;
                if (total > maxBytes) {
                    throw new ImageTooLargeException();
                }
                out.write(buf, 0, read);
            }
            return out.toByteArray();
        }
    }

    private static String readStreamUtf8(InputStream stream) throws IOException {
        if (stream == null) {
            return "";
        }
        try (InputStream in = stream) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int read;
            while ((read = in.read(buf)) != -1) {
                out.write(buf, 0, read);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private void recordImageError(String message) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("kind", "image_error");
            obj.put("error", message);
            obj.put("ts", System.currentTimeMillis());
            setPendingShareJson(obj.toString());
        } catch (JSONException ignored) {
        }
    }

    private synchronized void setPendingShareJson(String json) {
        this.pendingShareJson = json;
    }

    private synchronized String getPendingShareJson() {
        return this.pendingShareJson;
    }

    private void showToastOnUiThread(final String message, final int duration) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (!isFinishing() && !isDestroyed()) {
                    Toast.makeText(MainActivity.this, message, duration).show();
                }
            }
        });
    }

    private void dispatchRouteIntentToWebView(final String route) {
        if (route == null || route.isEmpty()) {
            return;
        }
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (!isFinishing() && !isDestroyed() && webView != null && pageLoaded) {
                    String js = "window.dispatchEvent(new CustomEvent('aza-route-intent',{detail:"
                            + JSONObject.quote(route) + "}))";
                    webView.evaluateJavascript(js, null);
                }
            }
        });
    }

    private void dispatchSharePendingToWebView() {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (!isFinishing() && !isDestroyed() && webView != null && pageLoaded) {
                    webView.evaluateJavascript(
                            "window.dispatchEvent(new CustomEvent('aza-share-pending'))",
                            null
                    );
                }
            }
        });
    }

    private static String buildBootUrl(boolean live, String route) {
        String base = live ? LIVE_URL : OFFLINE_URL;
        if (route == null || route.isEmpty()) {
            return base;
        }
        String query = route.startsWith("?") ? route.substring(1) : route;
        if (query.isEmpty()) {
            return base;
        }
        return base + (base.contains("?") ? "&" : "?") + query;
    }

    private static final class ImageTooLargeException extends Exception {
    }

    private void configureWindowAndInsets(final View root) {
        final Window window = getWindow();
        window.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
        window.clearFlags(
                WindowManager.LayoutParams.FLAG_TRANSLUCENT_STATUS
                        | WindowManager.LayoutParams.FLAG_TRANSLUCENT_NAVIGATION
        );
        window.setStatusBarColor(BG_COLOR);
        window.setNavigationBarColor(BG_COLOR);

        if (Build.VERSION.SDK_INT >= 28) {
            WindowManager.LayoutParams lp = window.getAttributes();
            lp.layoutInDisplayCutoutMode =
                    WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            window.setAttributes(lp);
        }

        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false);
            WindowInsetsController controller = window.getInsetsController();
            if (controller != null) {
                controller.setSystemBarsAppearance(
                        0,
                        WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                                | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
                );
            }
            root.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
                @Override
                public WindowInsets onApplyWindowInsets(View v, WindowInsets insets) {
                    Insets i = insets.getInsets(
                            WindowInsets.Type.systemBars()
                                    | WindowInsets.Type.displayCutout()
                                    | WindowInsets.Type.ime()
                    );
                    v.setPadding(i.left, i.top, i.right, i.bottom);
                    return WindowInsets.CONSUMED;
                }
            });
        } else {
            View decor = window.getDecorView();
            int flags = decor.getSystemUiVisibility();
            flags &= ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            flags &= ~View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            decor.setSystemUiVisibility(flags);

            root.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
                @Override
                public WindowInsets onApplyWindowInsets(View v, WindowInsets insets) {
                    int left = insets.getSystemWindowInsetLeft();
                    int top = insets.getSystemWindowInsetTop();
                    int right = insets.getSystemWindowInsetRight();
                    int bottom = insets.getSystemWindowInsetBottom();
                    if (Build.VERSION.SDK_INT >= 28) {
                        DisplayCutout cutout = insets.getDisplayCutout();
                        if (cutout != null) {
                            left = Math.max(left, cutout.getSafeInsetLeft());
                            top = Math.max(top, cutout.getSafeInsetTop());
                            right = Math.max(right, cutout.getSafeInsetRight());
                            bottom = Math.max(bottom, cutout.getSafeInsetBottom());
                        }
                    }
                    v.setPadding(left, top, right, bottom);
                    return insets.consumeSystemWindowInsets();
                }
            });
        }
    }

    private void configureWebView(WebView wv) {
        WebSettings settings = wv.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);

        wv.addJavascriptInterface(new ZoeAndroidBridge(), "ZoeAndroid");

        wv.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                pageLoaded = true;
                String deferredRoute = pendingRouteDispatch;
                pendingRouteDispatch = null;
                if (deferredRoute != null) {
                    dispatchRouteIntentToWebView(deferredRoute);
                }
                if (getPendingShareJson() != null) {
                    dispatchSharePendingToWebView();
                }
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                if (request == null || request.getUrl() == null) {
                    return null;
                }
                Uri uri = request.getUrl();
                if (!"https".equalsIgnoreCase(uri.getScheme())
                        || !"zoe.local".equalsIgnoreCase(uri.getHost())) {
                    return null;
                }
                return handleLocalAssetRequest(uri);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (request == null || request.getUrl() == null) {
                    return false;
                }
                Uri uri = request.getUrl();
                String scheme = uri.getScheme();
                String host = uri.getHost();
                if ("data".equalsIgnoreCase(scheme)
                        || "blob".equalsIgnoreCase(scheme)
                        || "about".equalsIgnoreCase(scheme)) {
                    return false;
                }
                if (host != null && ("127.0.0.1".equalsIgnoreCase(host)
                        || "localhost".equalsIgnoreCase(host)
                        || "zoe.local".equalsIgnoreCase(host))) {
                    return false;
                }
                if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, uri));
                    } catch (ActivityNotFoundException ignored) {
                    }
                    return true;
                }
                return false;
            }
        });

        wv.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                if (request == null) {
                    return;
                }
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        if (isFinishing() || isDestroyed()) {
                            request.deny();
                            return;
                        }
                        Uri origin = request.getOrigin();
                        String host = origin != null ? origin.getHost() : null;
                        boolean trustedOrigin = host != null
                                && ("127.0.0.1".equalsIgnoreCase(host)
                                || "localhost".equalsIgnoreCase(host)
                                || "zoe.local".equalsIgnoreCase(host));

                        boolean wantsAudio = false;
                        String[] resources = request.getResources();
                        if (resources != null) {
                            for (String res : resources) {
                                if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(res)) {
                                    wantsAudio = true;
                                    break;
                                }
                            }
                        }

                        if (!trustedOrigin || !wantsAudio) {
                            request.deny();
                            return;
                        }

                        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                                == PackageManager.PERMISSION_GRANTED) {
                            request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                        } else {
                            if (pendingPermissionRequest != null) {
                                pendingPermissionRequest.deny();
                            }
                            pendingPermissionRequest = request;
                            requestPermissions(
                                    new String[]{Manifest.permission.RECORD_AUDIO},
                                    REQ_RECORD_AUDIO
                            );
                        }
                    }
                });
            }

            @Override
            public void onPermissionRequestCanceled(final PermissionRequest request) {
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        if (pendingPermissionRequest == request) {
                            pendingPermissionRequest = null;
                        }
                    }
                });
            }
        });
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_RECORD_AUDIO && pendingPermissionRequest != null) {
            PermissionRequest req = pendingPermissionRequest;
            pendingPermissionRequest = null;
            if (grantResults != null
                    && grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                req.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
            } else {
                req.deny();
            }
        }
    }

    private WebResourceResponse handleLocalAssetRequest(Uri uri) {
        String rawPath = uri.getPath();
        if (rawPath == null) {
            rawPath = "/";
        }
        if (rawPath.indexOf('\0') >= 0 || rawPath.indexOf('\\') >= 0) {
            return notFoundResponse();
        }
        String[] segments = rawPath.split("/");
        for (String seg : segments) {
            if ("..".equals(seg)) {
                return notFoundResponse();
            }
        }

        String relPath = rawPath.startsWith("/") ? rawPath.substring(1) : rawPath;
        if (relPath.isEmpty()) {
            relPath = "index.html";
        }

        if (relPath.startsWith("api/")
                || relPath.startsWith("ws/")
                || relPath.startsWith("download/")
                || "api".equals(relPath)
                || "ws".equals(relPath)
                || "download".equals(relPath)
                || "zine".equals(relPath)
                || "zine/".equals(relPath)
                || "poems/zine".equals(relPath)
                || "poems/zine/".equals(relPath)) {
            return notFoundResponse();
        }

        String assetPath = "www/" + relPath;
        InputStream stream = null;
        String resolvedRelPath = relPath;
        try {
            stream = getAssets().open(assetPath);
        } catch (IOException missing) {
            int lastSlash = relPath.lastIndexOf('/');
            String lastSeg = lastSlash >= 0 ? relPath.substring(lastSlash + 1) : relPath;
            boolean hasExtension = lastSeg.indexOf('.') >= 0;
            if (!hasExtension) {
                try {
                    stream = getAssets().open("www/index.html");
                    resolvedRelPath = "index.html";
                } catch (IOException fallbackMissing) {
                    return notFoundResponse();
                }
            } else {
                return notFoundResponse();
            }
        }

        String mimeType = mimeTypeForPath(resolvedRelPath);
        String encoding = encodingForMime(mimeType);
        Map<String, String> headers = new HashMap<String, String>();
        headers.put("Cache-Control", "no-cache");
        return new WebResourceResponse(mimeType, encoding, 200, "OK", headers, stream);
    }

    private WebResourceResponse notFoundResponse() {
        byte[] body = "404 Not Found".getBytes(StandardCharsets.UTF_8);
        return new WebResourceResponse(
                "text/plain",
                "utf-8",
                404,
                "Not Found",
                Collections.singletonMap("Cache-Control", "no-store"),
                new ByteArrayInputStream(body)
        );
    }

    private static String mimeTypeForPath(String path) {
        String lower = path.toLowerCase(Locale.US);
        if (lower.endsWith(".html")) {
            return "text/html";
        }
        if (lower.endsWith(".js") || lower.endsWith(".mjs")) {
            return "application/javascript";
        }
        if (lower.endsWith(".css")) {
            return "text/css";
        }
        if (lower.endsWith(".svg")) {
            return "image/svg+xml";
        }
        if ("manifest.json".equals(lower) || lower.endsWith("/manifest.json")) {
            return "application/manifest+json";
        }
        if (lower.endsWith(".json")) {
            return "application/json";
        }
        if (lower.endsWith(".png")) {
            return "image/png";
        }
        if (lower.endsWith(".ico")) {
            return "image/x-icon";
        }
        if (lower.endsWith(".woff2")) {
            return "font/woff2";
        }
        return "application/octet-stream";
    }

    private static String encodingForMime(String mimeType) {
        if ("text/html".equals(mimeType)
                || "application/javascript".equals(mimeType)
                || "text/css".equals(mimeType)
                || "image/svg+xml".equals(mimeType)
                || "application/json".equals(mimeType)
                || "application/manifest+json".equals(mimeType)) {
            return "utf-8";
        }
        return null;
    }

    private void probeAndBoot() {
        executor.execute(new Runnable() {
            @Override
            public void run() {
                boolean reachable = probeVmHealth();
                offlineMode = !reachable;
                String initialRoute = pendingInitialRoute;
                pendingInitialRoute = null;
                loadOnUiThread(buildBootUrl(reachable, initialRoute));
            }
        });
    }

    private boolean probeVmHealth() {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(HEALTH_URL);
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(PROBE_TIMEOUT_MS);
            conn.setReadTimeout(PROBE_TIMEOUT_MS);
            conn.setUseCaches(false);
            int code = conn.getResponseCode();
            return code == 200;
        } catch (IOException ignored) {
            return false;
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    private void loadOnUiThread(final String url) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (!isFinishing() && !isDestroyed() && webView != null) {
                    pageLoaded = false;
                    webView.loadUrl(url);
                }
            }
        });
    }

    private static boolean isAllowedSyncKey(String key) {
        return KEY_OFFLINE_POEMS.equals(key)
                || KEY_OFFLINE_NOTES.equals(key)
                || KEY_LAST_SELFTEST.equals(key)
                || KEY_SELFTEST_PROBE.equals(key);
    }

    private static double round1(double value) {
        return Math.round(value * 10.0) / 10.0;
    }

    private static String mapThermalStatus(int code) {
        switch (code) {
            case 0:
                return "none";
            case 1:
                return "light";
            case 2:
                return "moderate";
            case 3:
                return "severe";
            case 4:
                return "critical";
            case 5:
                return "emergency";
            case 6:
                return "shutdown";
            default:
                return "unknown";
        }
    }

    private static String mapBatteryStatus(int status) {
        switch (status) {
            case BatteryManager.BATTERY_STATUS_CHARGING:
                return "charging";
            case BatteryManager.BATTERY_STATUS_DISCHARGING:
                return "discharging";
            case BatteryManager.BATTERY_STATUS_FULL:
                return "full";
            case BatteryManager.BATTERY_STATUS_NOT_CHARGING:
                return "not_charging";
            default:
                return "unknown";
        }
    }

    private static String mapPluggedSource(int plugged) {
        if ((plugged & BatteryManager.BATTERY_PLUGGED_AC) != 0) {
            return "ac";
        }
        if ((plugged & BatteryManager.BATTERY_PLUGGED_USB) != 0) {
            return "usb";
        }
        if ((plugged & BatteryManager.BATTERY_PLUGGED_WIRELESS) != 0) {
            return "wireless";
        }
        if ((plugged & BatteryManager.BATTERY_PLUGGED_DOCK) != 0) {
            return "dock";
        }
        return "none";
    }

    private class ZoeAndroidBridge {
        @JavascriptInterface
        public boolean isOfflineApk() {
            return offlineMode;
        }

        @JavascriptInterface
        public String getAppVersion() {
            return APP_VERSION;
        }

        @JavascriptInterface
        @SuppressWarnings("deprecation")
        public String getDeviceTelemetry() {
            try {
                JSONObject obj = new JSONObject();
                obj.put("source", "android_webview");
                obj.put("sdk_int", Build.VERSION.SDK_INT);
                obj.put("model", Build.MODEL != null ? Build.MODEL : "");
                obj.put("device", Build.DEVICE != null ? Build.DEVICE : "");
                obj.put("hardware", Build.HARDWARE != null ? Build.HARDWARE : "");
                if (Build.VERSION.SDK_INT >= 31) {
                    obj.put(
                            "soc_manufacturer",
                            Build.SOC_MANUFACTURER != null ? Build.SOC_MANUFACTURER : JSONObject.NULL
                    );
                    obj.put(
                            "soc_model",
                            Build.SOC_MODEL != null ? Build.SOC_MODEL : JSONObject.NULL
                    );
                } else {
                    obj.put("soc_manufacturer", JSONObject.NULL);
                    obj.put("soc_model", JSONObject.NULL);
                }
                String abi = "";
                if (Build.SUPPORTED_ABIS != null && Build.SUPPORTED_ABIS.length > 0
                        && Build.SUPPORTED_ABIS[0] != null) {
                    abi = Build.SUPPORTED_ABIS[0];
                }
                obj.put("abi", abi);

                obj.put("battery_pct", JSONObject.NULL);
                obj.put("is_charging", false);
                obj.put("battery_status", "unknown");
                obj.put("plugged", "none");
                obj.put("battery_temp_c", JSONObject.NULL);
                obj.put("current_ua", JSONObject.NULL);
                obj.put("voltage_mv", JSONObject.NULL);
                obj.put("power_mw", JSONObject.NULL);

                try {
                    BatteryManager bm = (BatteryManager) getSystemService(Context.BATTERY_SERVICE);
                    Intent batteryIntent = registerReceiver(
                            null,
                            new IntentFilter(Intent.ACTION_BATTERY_CHANGED)
                    );

                    boolean batteryPctSet = false;
                    boolean chargingSet = false;
                    int currentUaVal = Integer.MIN_VALUE;
                    if (bm != null) {
                        int cap = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
                        if (cap != Integer.MIN_VALUE && cap >= 0 && cap <= 100) {
                            obj.put("battery_pct", cap);
                            batteryPctSet = true;
                        }
                        int currentUa = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW);
                        if (currentUa != Integer.MIN_VALUE) {
                            currentUaVal = currentUa;
                            obj.put("current_ua", currentUa);
                        }
                        obj.put("is_charging", bm.isCharging());
                        chargingSet = true;
                    }

                    if (batteryIntent != null) {
                        if (!batteryPctSet) {
                            int level = batteryIntent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
                            int scale = batteryIntent.getIntExtra(BatteryManager.EXTRA_SCALE, -1);
                            if (level >= 0 && scale > 0) {
                                int pct = Math.round((level * 100.0f) / scale);
                                pct = Math.max(0, Math.min(100, pct));
                                obj.put("battery_pct", pct);
                            }
                        }
                        int status = batteryIntent.getIntExtra(
                                BatteryManager.EXTRA_STATUS,
                                BatteryManager.BATTERY_STATUS_UNKNOWN
                        );
                        obj.put("battery_status", mapBatteryStatus(status));
                        if (!chargingSet) {
                            obj.put(
                                    "is_charging",
                                    status == BatteryManager.BATTERY_STATUS_CHARGING
                                            || status == BatteryManager.BATTERY_STATUS_FULL
                            );
                        }
                        int plugged = batteryIntent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0);
                        obj.put("plugged", mapPluggedSource(plugged));
                        int tempTenths = batteryIntent.getIntExtra(
                                BatteryManager.EXTRA_TEMPERATURE,
                                Integer.MIN_VALUE
                        );
                        if (tempTenths > 0) {
                            obj.put("battery_temp_c", round1(tempTenths / 10.0));
                        }
                        int voltageMv = batteryIntent.getIntExtra(BatteryManager.EXTRA_VOLTAGE, -1);
                        if (voltageMv > 0) {
                            obj.put("voltage_mv", voltageMv);
                            if (currentUaVal != Integer.MIN_VALUE) {
                                double powerMw = round1(
                                        (Math.abs((double) currentUaVal) / 1000.0) * (voltageMv / 1000.0)
                                );
                                if (powerMw >= 0.0 && powerMw <= 250000.0) {
                                    obj.put("power_mw", powerMw);
                                }
                            }
                        }
                    }
                } catch (Throwable ignored) {
                }

                obj.put("thermal_status", "unknown");
                obj.put("thermal_code", JSONObject.NULL);
                obj.put("thermal_headroom", JSONObject.NULL);
                obj.put("power_save_mode", false);

                try {
                    PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
                    if (pm != null) {
                        obj.put("power_save_mode", pm.isPowerSaveMode());
                        if (Build.VERSION.SDK_INT >= 29) {
                            int thermalCode = pm.getCurrentThermalStatus();
                            if (thermalCode >= 0 && thermalCode <= 6) {
                                obj.put("thermal_code", thermalCode);
                            }
                            obj.put("thermal_status", mapThermalStatus(thermalCode));
                        }
                        if (Build.VERSION.SDK_INT >= 30) {
                            try {
                                float hr = pm.getThermalHeadroom(10);
                                if (!Float.isNaN(hr) && !Float.isInfinite(hr)
                                        && hr >= 0.0f && hr <= 10.0f) {
                                    obj.put("thermal_headroom", Math.round(hr * 100.0) / 100.0);
                                }
                            } catch (Throwable ignored) {
                            }
                        }
                    }
                } catch (Throwable ignored) {
                }

                obj.put("display_hz", JSONObject.NULL);
                try {
                    Display d = (Build.VERSION.SDK_INT >= 30)
                            ? getDisplay()
                            : getWindowManager().getDefaultDisplay();
                    if (d != null) {
                        float hz = d.getRefreshRate();
                        if (!Float.isNaN(hz) && !Float.isInfinite(hz)
                                && hz > 0.0f && hz >= 1.0f && hz <= 360.0f) {
                            obj.put("display_hz", round1(hz));
                        }
                    }
                } catch (Throwable ignored) {
                }

                obj.put("storage_free_gb", JSONObject.NULL);
                obj.put("storage_total_gb", JSONObject.NULL);
                try {
                    StatFs sf = new StatFs(Environment.getDataDirectory().getPath());
                    long totalBytes = sf.getTotalBytes();
                    if (totalBytes > 0L) {
                        long availBytes = Math.max(0L, sf.getAvailableBytes());
                        obj.put("storage_free_gb", round1(availBytes / 1073741824.0));
                        obj.put("storage_total_gb", round1(totalBytes / 1073741824.0));
                    }
                } catch (Throwable ignored) {
                }

                obj.put("ram_avail_mb", JSONObject.NULL);
                obj.put("ram_total_mb", JSONObject.NULL);
                obj.put("ram_used_pct", JSONObject.NULL);
                obj.put("low_memory", false);
                obj.put("threshold_mb", JSONObject.NULL);

                try {
                    ActivityManager am = (ActivityManager) getSystemService(Context.ACTIVITY_SERVICE);
                    if (am != null) {
                        ActivityManager.MemoryInfo mi = new ActivityManager.MemoryInfo();
                        am.getMemoryInfo(mi);
                        double mib = 1024.0 * 1024.0;
                        double availMb = Math.max(0.0, round1(mi.availMem / mib));
                        double totalMb = Math.max(0.0, round1(mi.totalMem / mib));
                        double thresholdMb = Math.max(0.0, round1(mi.threshold / mib));
                        obj.put("ram_avail_mb", availMb);
                        obj.put("ram_total_mb", totalMb);
                        obj.put("low_memory", mi.lowMemory);
                        obj.put("threshold_mb", thresholdMb);
                        if (mi.totalMem > 0L) {
                            double usedPct = round1(
                                    ((double) (mi.totalMem - mi.availMem) * 100.0)
                                            / (double) mi.totalMem
                            );
                            usedPct = Math.max(0.0, Math.min(100.0, usedPct));
                            obj.put("ram_used_pct", usedPct);
                        }
                    }
                } catch (Throwable ignored) {
                }

                obj.put("metered", false);
                obj.put("validated", false);
                obj.put("transport", "unknown");

                try {
                    ConnectivityManager cm = (ConnectivityManager) getSystemService(
                            Context.CONNECTIVITY_SERVICE
                    );
                    if (cm != null) {
                        obj.put("metered", cm.isActiveNetworkMetered());
                        Network activeNet = cm.getActiveNetwork();
                        if (activeNet == null) {
                            obj.put("validated", false);
                            obj.put("transport", "none");
                        } else {
                            NetworkCapabilities caps = cm.getNetworkCapabilities(activeNet);
                            if (caps == null) {
                                obj.put("validated", false);
                                obj.put("transport", "none");
                            } else {
                                obj.put(
                                        "validated",
                                        caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
                                );
                                String transport = "unknown";
                                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                                    transport = "wifi";
                                } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)) {
                                    transport = "cellular";
                                } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) {
                                    transport = "ethernet";
                                } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                                    transport = "vpn";
                                }
                                obj.put("transport", transport);
                            }
                        }
                    }
                } catch (Throwable ignored) {
                }

                obj.put("offline_apk", offlineMode);
                obj.put("ts", System.currentTimeMillis());
                return obj.toString();
            } catch (Throwable ignored) {
                return "{}";
            }
        }

        @JavascriptInterface
        public void openLiveVm() {
            offlineMode = false;
            loadOnUiThread(LIVE_URL);
        }

        @JavascriptInterface
        public boolean tryConnectVm() {
            if (probeVmHealth()) {
                offlineMode = false;
                loadOnUiThread(LIVE_URL);
                return true;
            }
            return false;
        }

        @JavascriptInterface
        public synchronized String consumePendingShare() {
            String share = pendingShareJson;
            pendingShareJson = null;
            return share;
        }

        @JavascriptInterface
        @SuppressWarnings("deprecation")
        public void haptic(String kind) {
            try {
                Vibrator vibrator = null;
                if (Build.VERSION.SDK_INT >= 31) {
                    VibratorManager vm = (VibratorManager) getSystemService(Context.VIBRATOR_MANAGER_SERVICE);
                    if (vm != null) {
                        vibrator = vm.getDefaultVibrator();
                    }
                } else {
                    vibrator = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
                }
                if (vibrator == null || !vibrator.hasVibrator()) {
                    return;
                }
                String k = kind != null ? kind.toLowerCase(Locale.US) : "";
                VibrationEffect effect;
                if ("tick".equals(k)) {
                    effect = VibrationEffect.createOneShot(12L, 80);
                } else if ("key".equals(k)) {
                    effect = VibrationEffect.createOneShot(16L, 110);
                } else if ("beat".equals(k)) {
                    effect = VibrationEffect.createOneShot(24L, 170);
                } else if ("chill".equals(k)) {
                    effect = VibrationEffect.createWaveform(
                            new long[]{0L, 28L, 35L, 55L},
                            new int[]{0, 180, 0, 255},
                            -1
                    );
                } else {
                    effect = VibrationEffect.createOneShot(14L, 100);
                }
                vibrator.vibrate(effect);
            } catch (Throwable ignored) {
            }
        }

        @JavascriptInterface
        public String getOfflineSyncStore(String key) {
            if (!isAllowedSyncKey(key)) {
                return null;
            }
            SharedPreferences prefs = getSharedPreferences(PREFS_OFFLINE_SYNC, MODE_PRIVATE);
            return prefs.getString(key, null);
        }

        @JavascriptInterface
        public void setOfflineSyncStore(String key, String json) {
            if (!isAllowedSyncKey(key)) {
                return;
            }
            SharedPreferences prefs = getSharedPreferences(PREFS_OFFLINE_SYNC, MODE_PRIVATE);
            if (json == null) {
                prefs.edit().remove(key).apply();
            } else {
                prefs.edit().putString(key, json).apply();
            }
        }
    }

    private void handleBackNavigation() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            moveTaskToBack(true);
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        handleBackNavigation();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            handleBackNavigation();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    protected void onDestroy() {
        if (pendingPermissionRequest != null) {
            pendingPermissionRequest.deny();
            pendingPermissionRequest = null;
        }
        if (executor != null) {
            executor.shutdownNow();
            executor = null;
        }
        if (webView != null) {
            if (rootLayout != null) {
                rootLayout.removeView(webView);
            }
            webView.stopLoading();
            webView.removeJavascriptInterface("ZoeAndroid");
            webView.loadUrl("about:blank");
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
