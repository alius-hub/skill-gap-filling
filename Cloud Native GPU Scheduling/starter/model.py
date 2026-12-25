"""每行是 (图片张数, 处理耗时毫秒)，样本是虚构的。"""
SAMPLES = [(1, 3), (2, 5), (3, 7), (4, 9)]


def fit(samples):
    """用最小二乘法求直线的斜率和截距。"""
    mean_x = sum(x for x, y in samples) / len(samples)
    mean_y = sum(y for x, y in samples) / len(samples)
    denominator = sum((x - mean_x) ** 2 for x, y in samples)
    if denominator == 0:
        raise ValueError("Training needs different batch sizes")
    slope = sum((x - mean_x) * (y - mean_y) for x, y in samples) / denominator
    return slope, mean_y - slope * mean_x


# 启动时计算一次，所有请求复用。
SLOPE, INTERCEPT = fit(SAMPLES)


def predict(batch):
    return SLOPE * batch + INTERCEPT


if __name__ == "__main__":
    print("slope =", SLOPE, "intercept =", INTERCEPT)
    print("batch = 5, predicted_ms =", predict(5))
