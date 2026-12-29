using System;
using System.IO;
using System.Text;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

// Input is a redacted PNG on stdin. No filenames, shell commands, or network.
internal static class LocalOcr {
    static int Main() {
        Console.OutputEncoding = new UTF8Encoding(false);
        try {
            var engine = OcrEngine.TryCreateFromUserProfileLanguages();
            if (engine == null) return 2;
            using (var input = new InMemoryRandomAccessStream()) {
                using (var writer = new DataWriter(input)) {
                    writer.WriteBytes(Convert.FromBase64String(Console.In.ReadToEnd()));
                    writer.StoreAsync().AsTask().GetAwaiter().GetResult();
                    writer.DetachStream();
                }
                input.Seek(0);
                var decoder = BitmapDecoder.CreateAsync(input).AsTask().GetAwaiter().GetResult();
                using (var bitmap = decoder.GetSoftwareBitmapAsync(
                    BitmapPixelFormat.Bgra8, BitmapAlphaMode.Ignore).AsTask().GetAwaiter().GetResult()) {
                    var result = engine.RecognizeAsync(bitmap).AsTask().GetAwaiter().GetResult();
                    Console.Write(result.Text);
                }
            }
            return 0;
        } catch (Exception e) {
            Console.Error.Write(e.GetType().Name);
            return 1;
        }
    }
}
