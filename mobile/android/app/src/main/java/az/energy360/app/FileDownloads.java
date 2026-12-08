package az.energy360.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.util.Log;
import android.webkit.MimeTypeMap;
import android.webkit.URLUtil;
import android.webkit.WebView;
import android.widget.Toast;
import androidx.annotation.RequiresApi;
import androidx.core.content.FileProvider;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.text.SimpleDateFormat;
import java.util.Collections;
import java.util.Date;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

/**
 * The web app exports PDF, Excel and CSV by fetching the file (with its X-User-Id header) into a
 * blob and clicking a temporary {@code <a download href="blob:...">}. A browser saves that; an
 * Android WebView ignores it. Here the click is caught inside the page, the blob is read there and
 * handed to the app, which saves it to Download/Energy360 and opens it.
 */
final class FileDownloads {

    private static final String TAG = "Energy360";
    private static final String JS_OBJECT = "energy360Files";
    private static final String FOLDER = "Energy360";
    private static final ExecutorService IO = Executors.newSingleThreadExecutor();

    /**
     * Runs at the start of every page from the app's own origin. The blob is fetched during the
     * click itself, before the page revokes its URL (it does so after one second).
     */
    private static final String PAGE_SCRIPT = """
        (function () {
          if (window.__energy360Save) return;
          function save(href, name) {
            var app = window.energy360Files;
            fetch(href)
              .then(function (res) { return res.blob(); })
              .then(function (blob) {
                return new Promise(function (resolve, reject) {
                  var reader = new FileReader();
                  reader.onload = function () { resolve({ type: blob.type, url: String(reader.result) }); };
                  reader.onerror = function () { reject(reader.error); };
                  reader.readAsDataURL(blob);
                });
              })
              .then(function (file) {
                app.postMessage(JSON.stringify({ name: name || "", type: file.type, data: file.url.slice(file.url.indexOf(",") + 1) }));
              })
              .catch(function (err) { app.postMessage(JSON.stringify({ error: String(err) })); });
          }
          function isFile(a) {
            return a instanceof HTMLAnchorElement && a.hasAttribute("download") && /^(blob|data):/.test(a.href) && !!window.energy360Files;
          }
          var click = HTMLAnchorElement.prototype.click;
          HTMLAnchorElement.prototype.click = function () {
            if (isFile(this)) { save(this.href, this.download); return; }
            return click.apply(this, arguments);
          };
          window.addEventListener("click", function (e) {
            var a = e.target && e.target.closest ? e.target.closest("a[download]") : null;
            if (!e.defaultPrevented && isFile(a)) { e.preventDefault(); save(a.href, a.download); }
          });
          window.__energy360Save = function (href, name) {
            if (!window.energy360Files) return false;
            save(href, name);
            return true;
          };
        })();
        """;

    private FileDownloads() {}

    static void install(Activity activity, WebView webView, String origin) {
        if (
            !WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) ||
            !WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)
        ) {
            Log.w(TAG, "This WebView is too old for in-app downloads");
            return;
        }
        Set<String> origins = Collections.singleton(origin);
        WebViewCompat.addWebMessageListener(webView, JS_OBJECT, origins, (view, message, sourceOrigin, isMainFrame, reply) -> {
            String data = message.getData();
            if (data != null) receive(activity, data);
        });
        WebViewCompat.addDocumentStartJavaScript(webView, PAGE_SCRIPT, origins);

        // Anything the page script did not catch arrives here.
        webView.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            if (url.startsWith("blob:") || url.startsWith("data:")) {
                String name = contentDisposition == null || contentDisposition.isEmpty()
                    ? ""
                    : URLUtil.guessFileName(url, contentDisposition, mimeType);
                String js = "window.__energy360Save ? window.__energy360Save(" + JSONObject.quote(url) + ", " + JSONObject.quote(name) + ") : false";
                webView.evaluateJavascript(js, result -> {
                    if (!"true".equals(result)) toast(activity, activity.getString(R.string.download_failed));
                });
            } else {
                // A plain link to a file: the system browser downloads it.
                try {
                    activity.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                } catch (ActivityNotFoundException e) {
                    toast(activity, activity.getString(R.string.download_failed));
                }
            }
        });
    }

    private static void receive(Activity activity, String json) {
        IO.execute(() -> {
            try {
                JSONObject msg = new JSONObject(json);
                if (msg.has("error")) throw new IllegalStateException(msg.getString("error"));
                String mime = cleanMime(msg.optString("type"));
                String name = fileName(msg.optString("name"), mime);
                if (mime.isEmpty()) mime = mimeFromName(name);
                byte[] bytes = Base64.decode(msg.getString("data"), Base64.DEFAULT);
                Saved saved = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
                    ? saveToDownloads(activity, name, mime, bytes)
                    : saveToAppFolder(activity, name, bytes);
                final String type = mime;
                activity.runOnUiThread(() -> {
                    toast(activity, activity.getString(R.string.download_saved, saved.label));
                    open(activity, saved.uri, type);
                });
            } catch (Exception e) {
                Log.e(TAG, "Download failed", e);
                activity.runOnUiThread(() -> toast(activity, activity.getString(R.string.download_failed)));
            }
        });
    }

    private static final class Saved {

        final Uri uri;
        final String label;

        Saved(Uri uri, String label) {
            this.uri = uri;
            this.label = label;
        }
    }

    /** Android 10+: the shared Download folder, no storage permission needed. */
    @RequiresApi(Build.VERSION_CODES.Q)
    private static Saved saveToDownloads(Activity activity, String name, String mime, byte[] bytes) throws Exception {
        ContentResolver resolver = activity.getContentResolver();
        ContentValues values = new ContentValues();
        values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
        values.put(MediaStore.MediaColumns.MIME_TYPE, mime);
        values.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/" + FOLDER);
        values.put(MediaStore.MediaColumns.IS_PENDING, 1);
        Uri uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
        if (uri == null) throw new IllegalStateException("MediaStore insert failed");
        try (OutputStream out = resolver.openOutputStream(uri)) {
            if (out == null) throw new IllegalStateException("No output stream");
            out.write(bytes);
        } catch (Exception e) {
            resolver.delete(uri, null, null);
            throw e;
        }
        values.clear();
        values.put(MediaStore.MediaColumns.IS_PENDING, 0);
        resolver.update(uri, values, null, null);
        // MediaStore renames a duplicate to "name (1).pdf": report the name it really got.
        String savedName = name;
        try (Cursor c = resolver.query(uri, new String[] { MediaStore.MediaColumns.DISPLAY_NAME }, null, null, null)) {
            if (c != null && c.moveToFirst() && c.getString(0) != null) savedName = c.getString(0);
        }
        return new Saved(uri, "Download/" + FOLDER + "/" + savedName);
    }

    /** Android 8–9: the app's own Download folder (shared Download would need a storage permission). */
    private static Saved saveToAppFolder(Activity activity, String name, byte[] bytes) throws Exception {
        File dir = activity.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
        if (dir == null) dir = new File(activity.getFilesDir(), "downloads");
        if (!dir.exists() && !dir.mkdirs()) throw new IllegalStateException("Cannot create " + dir);
        File file = new File(dir, name);
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(bytes);
        }
        return new Saved(FileProvider.getUriForFile(activity, activity.getPackageName() + ".fileprovider", file), name);
    }

    private static void open(Activity activity, Uri uri, String mime) {
        Intent view = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            activity.startActivity(view);
        } catch (ActivityNotFoundException e) {
            // No viewer for this type (e.g. no spreadsheet app): the toast already says where the file is.
        }
    }

    private static String cleanMime(String type) {
        if (type == null) return "";
        int semicolon = type.indexOf(';');
        return (semicolon >= 0 ? type.substring(0, semicolon) : type).trim().toLowerCase(Locale.ROOT);
    }

    private static String mimeFromName(String name) {
        int dot = name.lastIndexOf('.');
        String mime = dot >= 0 ? MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substring(dot + 1).toLowerCase(Locale.ROOT)) : null;
        return mime != null ? mime : "application/octet-stream";
    }

    /** The page's own file name when it gave one, made safe for a file system; otherwise Energy360-date.ext. */
    private static String fileName(String requested, String mime) {
        String name = requested == null ? "" : requested.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_").trim();
        String ext = mime.isEmpty() ? null : MimeTypeMap.getSingleton().getExtensionFromMimeType(mime);
        if (name.isEmpty() || name.startsWith(".")) {
            name = "Energy360-" + new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(new Date());
        }
        if (ext != null && !name.contains(".")) name = name + "." + ext;
        return name;
    }

    private static void toast(Activity activity, String text) {
        Toast.makeText(activity, text, Toast.LENGTH_LONG).show();
    }
}
