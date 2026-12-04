# Bundled Arabic handwriting recognizer

The default line recognizer is FixFips/arabicocr-khatt (revision d1e394c), distributed under MIT. The required license text is in FIXFIPS_MIT_LICENSE.txt. The ONNX file and its checksum are recorded in arabicocr_khatt.json; the matching Arabic character bigram model is arabicocr_khatt_bigram_lm.json.

The upstream model card reports 6.09% character error rate on KHATT. That is the author's benchmark on KHATT and does not predict accuracy on Madar answer sheets. Madar currently has only two user-confirmed golden line samples. The bundled model produced one character error across those 24 characters (4.17% CER) on that small local check; the prior model produced eight (33.3%). These two lines are a smoke check, not enough evidence to certify production accuracy.

The model runs locally through the application's existing ONNX Runtime dependency. It does not send student images to an OCR service. Since decoder confidence is not calibrated and the Madar evaluation set is too small, this model currently routes every result to manual review. This avoids treating an uncalibrated high score as proof that a line is correct. Automatic acceptance should only be enabled after calibration on a representative, user-confirmed Madar handwriting set.

The application uses this handwriting recognizer as its only text-recognition model. PP-OCRv4-DBNet remains bundled only as a line detector; the print-oriented recognizer and smaller legacy CTC fallback are not part of the production extraction path.
