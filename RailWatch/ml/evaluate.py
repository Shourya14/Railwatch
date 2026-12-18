import argparse
import json
import torch
from ml.inference import LABELS
from ml.train import loader

def evaluate(model_file, data):
    model = torch.jit.load(model_file, map_location="cpu").eval()
    matrix = torch.zeros((len(LABELS), len(LABELS)), dtype=torch.int64)
    with torch.inference_mode():
        for images, labels in loader(data, False):
            for truth, guess in zip(labels, model(images).argmax(1)):
                matrix[truth, guess] += 1
    return {"labels": LABELS, "confusion_matrix": matrix.tolist(), "per_class": {
        label: {"precision": int(matrix[i,i])/int(matrix[:,i].sum()) if matrix[:,i].sum() else None,
                "recall": int(matrix[i,i])/int(matrix[i,:].sum()) if matrix[i,:].sum() else None,
                "support": int(matrix[i,:].sum())} for i, label in enumerate(LABELS)}}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("test_folder")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.model, args.test_folder), indent=2))
