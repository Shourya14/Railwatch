from pathlib import Path
import os
import threading

LABELS = ("rail_gap", "obstruction", "surface_defect", "no_defect")
_lock = threading.Lock()
_model = None

def analyze(image, sensor):
    global _model
    model_path = os.getenv("RAILWATCH_MODEL")
    if not model_path or not Path(model_path).is_file():
        try:
            from ml import vision
            return vision.analyze_cv(image, sensor)   # classical OpenCV check; never says "no defect"
        except Exception:
            return dict(label=None, confidence=None, description="Unconfirmed, inspect",
                        is_defect=None, source="awaiting_model")
    import torch
    from torchvision import transforms
    with _lock, torch.inference_mode():
        if _model is None:
            _model = torch.jit.load(model_path, map_location="cpu").eval()
        transform = transforms.Compose([
            transforms.Resize((224, 224)), transforms.ToTensor(),
            transforms.Normalize([.485,.456,.406], [.229,.224,.225])])
        scores = _model(transform(image.convert("RGB")).unsqueeze(0)).softmax(1)[0]
    index = int(scores.argmax())
    label, score = LABELS[index], float(scores[index])
    expected = {"IR_GAP": "rail_gap", "IR_OBSTRUCTION": "obstruction",
                "UV_OBJECT": "obstruction"}.get(sensor)
    threshold = .7 if label == expected else .85
    uncertain = score < threshold or (sensor.startswith("IR_") and label == "no_defect")
    return dict(label=label, confidence=score,
                description="Unconfirmed, inspect" if uncertain else
                ("No visible defect" if label == "no_defect" else f"Visible {label.replace('_', ' ')}"),
                is_defect=None if uncertain else label != "no_defect", source="mobilenet_v3")
