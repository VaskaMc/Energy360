package az.energy360.app;

import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebView;
import androidx.activity.EdgeToEdge;
import androidx.activity.SystemBarStyle;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.CapConfig;

/**
 * Energy360 is the live web app (server.url in capacitor.config.json) in a native shell.
 * Capacitor does the rest: the offline page (server.errorPath), the back button (@capacitor/app)
 * and the system bar insets (SystemBars). This class only adds file downloads, which a WebView
 * does not do by itself.
 */
public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // Light icons on transparent bars over the night window background (#08141a).
        EdgeToEdge.enable(this, SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT));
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
