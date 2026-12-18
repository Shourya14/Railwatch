import argparse
import random
from pathlib import Path

import torch
from torch import nn
from torchvision import datasets, models, transforms
from PIL import ImageFilter

from ml.inference import LABELS

class MotionBlur:
    def __call__(self, image):
        kernel = [0]*25
        if random.random() < .5:
            kernel[10:15] = [1]*5
        else:
            for index in range(5):
                kernel[index*5+2] = 1
        return image.filter(ImageFilter.Kernel((5,5), kernel, scale=5))

def loader(root, training):
    pipeline = [transforms.Resize((224,224))]
    if training:
        pipeline += [transforms.ColorJitter(brightness=.45, contrast=.3, saturation=.2),
                     transforms.RandomApply([MotionBlur()], p=.35)]
    pipeline += [transforms.ToTensor(),
                 transforms.Normalize([.485,.456,.406],[.229,.224,.225])]
    dataset = datasets.ImageFolder(root, transforms.Compose(pipeline))
    dataset.target_transform = lambda index: LABELS.index(dataset.classes[index])
    return torch.utils.data.DataLoader(dataset, batch_size=24, shuffle=training)

def train(data, out, epochs, pretrained):
    random.seed(42)
    torch.manual_seed(42)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = models.mobilenet_v3_small(weights=models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None)
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, len(LABELS))
    model.to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = torch.optim.AdamW(model.parameters(), lr=.0003)
    training, validation = loader(data/"train", True), loader(data/"val", False)
    best = -1
    out.parent.mkdir(parents=True, exist_ok=True)
    for epoch in range(epochs):
        model.train()
        for images, labels in training:
            optimizer.zero_grad()
            criterion(model(images.to(device)), labels.to(device)).backward()
            optimizer.step()
        model.eval()
        matrix = torch.zeros((len(LABELS), len(LABELS)))
        with torch.inference_mode():
            for images, labels in validation:
                guessed = model(images.to(device)).argmax(1).cpu()
                for truth, guess in zip(labels, guessed):
                    matrix[truth, guess] += 1
        recall = float((matrix.diag()/matrix.sum(1).clamp(min=1)).mean())
        print(f"epoch {epoch+1}: validation macro recall {recall:.3f}")
        if recall > best:
            best = recall
            torch.jit.script(model.cpu()).save(str(out))
            model.to(device)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--scratch", action="store_true")
    args = parser.parse_args()
    train(args.data, args.out, args.epochs, not args.scratch)
