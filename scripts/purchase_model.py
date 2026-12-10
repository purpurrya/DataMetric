import numpy as np
import pandas as pd

SPLIT_DATE = pd.Timestamp("2015-08-01")


def build_dataset(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values("timestamp")
    sessions = df.groupby("session_id").agg(
        visitor_id=("visitor_id", "first"),
        start=("timestamp", "min"),
        end=("timestamp", "max"),
    )
    bought = df[df["event_type"] == "transaction"]["session_id"].unique()
    sessions["bought"] = sessions.index.isin(bought).astype(int)

    before_buy = df[df["event_type"] != "transaction"]
    views = before_buy[before_buy["event_type"] == "view"].groupby("session_id").size()
    carts = before_buy[before_buy["event_type"] == "addtocart"]
    sessions["views"] = views.reindex(sessions.index, fill_value=0)
    sessions["carts"] = carts.groupby("session_id").size()
    sessions["cart_items"] = carts.groupby("session_id")["item_id"].nunique()
    sessions["items"] = before_buy.groupby("session_id")["item_id"].nunique()
    sessions["duration"] = (sessions["end"] - sessions["start"]).dt.total_seconds()

    sessions = sessions.sort_values("start")
    by_visitor = sessions.groupby("visitor_id")
    sessions["prev_sessions"] = by_visitor.cumcount()
    sessions["prev_purchases"] = by_visitor["bought"].cumsum() - sessions["bought"]

    sessions = sessions[sessions["carts"] > 0].copy()
    sessions["hour"] = sessions["start"].dt.hour
    sessions["weekday"] = sessions["start"].dt.weekday
    return sessions


def make_features(sessions: pd.DataFrame) -> pd.DataFrame:
    x = pd.DataFrame(index=sessions.index)
    for col in [
        "views",
        "carts",
        "cart_items",
        "items",
        "duration",
        "prev_sessions",
        "prev_purchases",
    ]:
        x[col] = np.log1p(sessions[col])
    x["views_per_item"] = sessions["views"] / sessions["items"]
    x["repeat_buyer"] = (sessions["prev_purchases"] > 0).astype(int)

    hours = pd.get_dummies(sessions["hour"], prefix="hour").astype(int)
    days = pd.get_dummies(sessions["weekday"], prefix="day").astype(int)
    return pd.concat([x, hours, days], axis=1)


def train_val_split(sessions: pd.DataFrame):
    x = make_features(sessions)
    y = sessions["bought"].to_numpy().reshape(-1, 1)
    train = (sessions["start"] < SPLIT_DATE).to_numpy()

    mean = x[train].mean()
    std = x[train].std().replace(0, 1)
    x = (x - mean) / std
    return (
        x[train].to_numpy(),
        y[train],
        x[~train].to_numpy(),
        y[~train],
        list(x.columns),
    )


def sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -30, 30)))


class MLP:
    def __init__(self, n_in, hidden=32, reg=None, lam=0.0, seed=0):
        rng = np.random.default_rng(seed)
        self.params = {
            "W1": rng.normal(0, np.sqrt(2 / n_in), (n_in, hidden)),
            "b1": np.zeros((1, hidden)),
            "W2": rng.normal(0, np.sqrt(1 / hidden), (hidden, 1)),
            "b2": np.zeros((1, 1)),
        }
        self.reg = reg
        self.lam = lam

    def forward(self, x):
        p = self.params
        self.x = x
        self.z1 = x @ p["W1"] + p["b1"]
        self.a1 = np.maximum(self.z1, 0)
        self.out = sigmoid(self.a1 @ p["W2"] + p["b2"])
        return self.out

    def loss(self, y):
        return log_loss(y, self.out)

    def backward(self, y):
        p = self.params
        n = len(y)
        d2 = (self.out - y) / n
        d1 = d2 @ p["W2"].T * (self.z1 > 0)
        grads = {
            "W2": self.a1.T @ d2,
            "b2": d2.sum(axis=0, keepdims=True),
            "W1": self.x.T @ d1,
            "b1": d1.sum(axis=0, keepdims=True),
        }
        if self.reg == "l2":
            grads["W1"] += self.lam * p["W1"]
            grads["W2"] += self.lam * p["W2"]
        return grads

    def shrink(self, lr):
        if self.reg != "l1":
            return
        for k in ["W1", "W2"]:
            w = self.params[k]
            self.params[k] = np.sign(w) * np.maximum(np.abs(w) - lr * self.lam, 0)


def log_loss(y, p):
    p = np.clip(p, 1e-7, 1 - 1e-7)
    return -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))


def roc_auc(y, p):
    y = y.ravel()
    ranks = pd.Series(p.ravel()).rank().to_numpy()
    n_pos = y.sum()
    n_neg = len(y) - n_pos
    return (ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def train(model, opt, x, y, x_val, y_val, epochs=40, batch=256, seed=0, schedule=None):
    rng = np.random.default_rng(seed)
    history = []
    lr0 = getattr(opt, "lr", None)
    for epoch in range(epochs):
        if schedule is not None:
            opt.lr = schedule(lr0, epoch)
        order = rng.permutation(len(x))
        for i in range(0, len(x), batch):
            idx = order[i : i + batch]
            model.forward(x[idx])
            opt.step(model.params, model.backward(y[idx]))
            model.shrink(opt.lr)

        model.forward(x)
        train_loss = model.loss(y)
        val_pred = model.forward(x_val)
        history.append(
            {
                "epoch": epoch + 1,
                "train_loss": train_loss,
                "val_loss": log_loss(y_val, val_pred),
                "val_auc": roc_auc(y_val, val_pred),
            }
        )
    return pd.DataFrame(history)
