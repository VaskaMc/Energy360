package az.energy360.app;

import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebView;
import androidx.activity.EdgeToEdge;
import androidx.activity.OnBackPressedCallback;
import androidx.activity.SystemBarStyle;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.CapConfig;

/**
 * Energy360 is the live web app (server.url in capacitor.config.json) in a native shell.
 * Capacitor shows the bundled offline page (server.errorPath) and pads the page for the system
 * bars (SystemBars). This class adds the back button and file downloads.
 */
public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // Light icons on transparent bars over the night window background (#08141a).
        EdgeToEdge.enable(this, SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT));

        // Back walks the page history; with nothing left to go back to, Android's default (leave the app).
        getOnBackPressedDispatcher().addCallback(
            this,
            new OnBackPressedCallback(true) {
                @Override
                public void handleOnBackPressed() {
                    WebView webView = bridge != null ? bridge.getWebView() : null;
                    // From the offline page, going back would only retry the page that failed.
                    boolean offline = webView != null && webView.getUrl() != null && webView.getUrl().equals(bridge.getErrorUrl());
                    if (webView != null && webView.canGoBack() && !offline) {
                        webView.goBack();
                    } else {
                        setEnabled(false);
                        getOnBackPressedDispatcher().onBackPressed();
                        setEnabled(true);
                    }
                }
            }
        );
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
