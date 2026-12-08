package az.energy360.app;

import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebView;
import androidx.activity.EdgeToEdge;
import androidx.activity.OnBackPressedCallback;
import androidx.activity.SystemBarStyle;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.CapConfig;

/**
 * Energy360 is the live web app (server.url in capacitor.config.json) in a native shell.
 * Capacitor shows the bundled offline page (server.errorPath). This class keeps the page out from
 * under the system bars and adds the back button and file downloads.
 */
public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        keepPageClearOfSystemBars();

        // Back walks the page history; with nothing left to go back to, the app goes to the background
        // (what Android 12+ does for an app's first screen, kept as is: the page stays where it was).
        getOnBackPressedDispatcher().addCallback(
            this,
            new OnBackPressedCallback(true) {
                @Override
                public void handleOnBackPressed() {
                    WebView webView = bridge != null ? bridge.getWebView() : null;
                    String url = webView != null ? webView.getUrl() : null;
                    // From the offline page, going back would only retry the page that failed.
                    boolean offline = url != null && url.equals(bridge.getErrorUrl());
                    // The site's home page is the app's first screen: back leaves, whatever the WebView history
                    // holds (a reload or a redirect can leave an entry behind the home page).
                    String path = url != null ? android.net.Uri.parse(url).getPath() : null;
                    boolean home = path == null || path.isEmpty() || path.equals("/");
                    if (webView != null && webView.canGoBack() && !offline && !home) {
                        webView.goBack();
                    } else {
                        moveTaskToBack(true);
                    }
                }
            }
        );
    }

    /**
     * Android 15+ draws every app edge to edge, and the site asks for it too (viewport-fit=cover), but
     * in its light theme light status-bar icons would vanish. So the page never goes under the bars:
     * the window is padded by the system-bar, cutout and keyboard insets, the bars show the night
     * window background (#08141a) with light icons in both of the site's themes, and the page is told
     * the insets are zero, so env(safe-area-inset-*) does not pad it a second time.
     * (Capacitor's SystemBars insets handling is off in capacitor.config.json: it would hand the insets
     * to the page whenever the page has viewport-fit=cover.)
     */
    private void keepPageClearOfSystemBars() {
        EdgeToEdge.enable(this, SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT));
        int bars = WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout();
        ViewCompat.setOnApplyWindowInsetsListener(getWindow().getDecorView(), (view, insets) -> {
            Insets barInsets = insets.getInsets(bars);
            int keyboard = insets.isVisible(WindowInsetsCompat.Type.ime()) ? insets.getInsets(WindowInsetsCompat.Type.ime()).bottom : 0;
            view.setPadding(barInsets.left, barInsets.top, barInsets.right, Math.max(barInsets.bottom, keyboard));
            // Zero, not CONSUMED: the WebView must still get an insets update to recompute its safe area.
            return new WindowInsetsCompat.Builder(insets).setInsets(bars, Insets.NONE).build();
        });
    }

    @Override
    protected void load() {
        // The WebView exists (setContentView ran) but has not loaded the site yet: hook downloads in
        // now, so the very first page already has them (the web app never reloads after that).
        WebView webView = findViewById(com.getcapacitor.android.R.id.webview);
        String serverUrl = CapConfig.loadDefault(this).getServerUrl();
        if (webView != null && serverUrl != null) {
            Uri server = Uri.parse(serverUrl);
            FileDownloads.install(this, webView, server.getScheme() + "://" + server.getAuthority());
        }
        super.load();
    }
}
