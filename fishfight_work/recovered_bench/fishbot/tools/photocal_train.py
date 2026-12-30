"""Train the photometric calibrator MLP and export pure-numpy weights to bot/photocal_weights.npz.

usage: python3 tools/photocal_train.py data/photocal_train.npz [hidden] [epochs]
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from sklearn.neural_network import MLPRegressor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def main():
    z = np.load(sys.argv[1]); X = z['X'].astype(np.float64); Y = z['Y'].astype(np.float64)
    hidden = int(sys.argv[2]) if len(sys.argv) > 2 else 160
    epochs = int(sys.argv[3]) if len(sys.argv) > 3 else 300
    n = len(X); rng = np.random.default_rng(0); perm = rng.permutation(n); nval = max(500, n//10)
    va, tr = perm[:nval], perm[nval:]
    mu = X[tr].mean(axis=0); sd = X[tr].std(axis=0) + 1e-6
    ymu = Y[tr].mean(axis=0); ysd = Y[tr].std(axis=0) + 1e-6
    Xn = (X - mu)/sd; Yn = (Y - ymu)/ysd
    mlp = MLPRegressor(hidden_layer_sizes=(hidden, hidden), activation='relu', alpha=1e-4, batch_size=128,
                       learning_rate_init=1e-3, max_iter=epochs, early_stopping=True, validation_fraction=0.1,
                       n_iter_no_change=25, random_state=0, verbose=False)
    mlp.fit(Xn[tr], Yn[tr])
    P = mlp.predict(Xn[va])*ysd + ymu; T = Y[va]
    names = ['dh', 'log_gamma', 'beta/255', 'log_kR', 'log_kB', 'log_alpha']
    print('validation (n=%d):' % nval)
    for i, nm in enumerate(names):
        err = P[:, i] - T[:, i]
        print('  %-9s rmse %.4f  mae %.4f' % (nm, np.sqrt(np.mean(err**2)), np.mean(np.abs(err))))
    dh_ok = np.mean(np.round(P[:, 0]) == T[:, 0]); dh_1 = np.mean(np.abs(np.round(P[:, 0]) - T[:, 0]) <= 1)
    print('  dh exact %.3f  within1 %.3f' % (dh_ok, dh_1))
    print('  gamma: median |rel err| %.3f ; kR median |rel err| %.3f' % (np.median(np.abs(np.exp(P[:, 1] - T[:, 1]) - 1)), np.median(np.abs(np.exp(P[:, 3] - T[:, 3]) - 1))))
    out = os.path.join(ROOT, 'bot', 'photocal_weights.npz')
    layers = {}
    for i, (W, b) in enumerate(zip(mlp.coefs_, mlp.intercepts_)):
        layers['W%d' % i] = W.astype(np.float32); layers['b%d' % i] = b.astype(np.float32)
    np.savez(out, mu=mu.astype(np.float32), sd=sd.astype(np.float32), ymu=ymu.astype(np.float32), ysd=ysd.astype(np.float32),
             nlayers=len(mlp.coefs_), **layers)
    print('saved', out, 'iters', mlp.n_iter_)

if __name__ == '__main__':
    main()
