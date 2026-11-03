import sys, numpy as np
import os; R=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0,R); sys.path.insert(0,os.path.join(R,'tests'))
from test_drt import zarc, zarc_gamma
from eisanalyzer import drt
cases = {'2ZARC': lambda f: 1.5+zarc(f,4,1e-5,.85)+zarc(f,10,1e-2,.75),
         '3ZARC': lambda f: 1+zarc(f,3,1e-5,.9)+zarc(f,6,1e-3,.8)+zarc(f,10,1e-1,.7)}
truth = {'2ZARC': lambda t: zarc_gamma(t,4,1e-5,.85)+zarc_gamma(t,10,1e-2,.75),
         '3ZARC': lambda t: zarc_gamma(t,3,1e-5,.9)+zarc_gamma(t,6,1e-3,.8)+zarc_gamma(t,10,1e-1,.7)}
ntrue={'2ZARC':2,'3ZARC':3}
for noise in (0.002, 0.005, 0.01):
  for cname in cases:
    for meth in ['gcv','mgcv','rgcv','lcurve']:
      errs, wrong = [], 0
      for seed in range(20):
        for fr in (np.logspace(6,-2,81), np.logspace(6,-1.3,44)):
          Z = cases[cname](fr); rng=np.random.default_rng(seed)
          Z = Z + noise*np.abs(Z)*(rng.standard_normal(len(fr))+1j*rng.standard_normal(len(fr)))
          r = drt.compute_drt(fr, Z, lam=meth)
          g = truth[cname](r.tau_fine); m=(r.tau_fine>2e-6)&(r.tau_fine<1/fr.min())
          errs.append(np.sqrt(np.mean((r.gamma_fine[m]-g[m])**2))/g.max())
          wrong += len(r.peaks(prominence=0.05)) != ntrue[cname]
      print(f'noise {noise:.3f} {cname} {meth:7s} rel RMS gamma err median {np.median(errs):.3f}  wrong #peaks (5% prom) {wrong}/40')
