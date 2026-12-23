using OpenQR;

var payload = new byte[] { 32, 65, 0, 66, 10, 32 };
var batch = Engine.Generate(payload, options: new Options { Version = 3, Scale = 3, Seed = 42 });
var entry = batch.Results.Single();
if (!entry.Payload.SequenceEqual(payload) || batch.Seed != 42 || entry.VerifiedFrames != 1 || entry.TotalFrames != 1 || entry.Version != 3 || entry.Image.Length < 8 || !entry.Image.AsSpan(0, 8).SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }))
    throw new InvalidOperationException("The managed/native result does not match the request.");
if (entry.BlockErrors.Length != entry.BlockCapacities.Length || entry.BlockErrors.Any(error => error != 0))
    throw new InvalidOperationException("Invalid Reed-Solomon metadata.");
var stamps = Engine.Generate(payload, entry.Image, new Options { Version = 4, Scale = 6, Stamps = true, StampCorners = "centers", StampRotation = "full", StampCenter = false }).Results.Single();
if (stamps.Picture || stamps.Svg != null || stamps.VerifiedFrames != 1 || stamps.ArtworkFraction != 0 || !stamps.Payload.SequenceEqual(payload))
    throw new InvalidOperationException("Unexpected stamped QR result.");
for (var category = 0; category < 3; ++category)
{
    var styles = Engine.Styles(category);
    if (styles.Count == 0) throw new InvalidOperationException("Missing native style catalog.");
    var preview = System.Xml.Linq.XElement.Parse(System.Text.Encoding.UTF8.GetString(Engine.StylePreview(category, styles.Keys.First())));
    if (preview.Name.LocalName != "svg") throw new InvalidOperationException("Invalid native style preview.");
}
try
{
    Engine.Generate(payload, options: new Options { Version = 3, Scale = 4 });
    throw new InvalidOperationException("The native option error was lost.");
}
catch (OpenQRException error) when (error.Status == 1) { }
foreach (var correction in new[] { 'L', 'M', 'Q', 'H' })
{
    var corrected = Engine.Generate(payload, options: new Options { Version = 3, Scale = 3, Seed = 42, ErrorCorrection = correction });
    if (corrected.Results.Single().ErrorCorrection != correction)
        throw new InvalidOperationException("The requested error correction was changed.");
}
try
{
    Engine.Generate(payload, options: new Options { Version = 3, Scale = 3, ErrorCorrection = 'A' });
    throw new InvalidOperationException("Invalid error correction was accepted.");
}
catch (ArgumentOutOfRangeException) { }
Console.WriteLine($"OpenQR {Engine.Version}: .NET ABI smoke passed");
