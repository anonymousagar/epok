# Checkout repair lab

A small test fixture for [Production Issue Resolver](https://github.com/anonymousagar/epok). The starting commit deliberately contains two mistakes. Standard delivery costs $5 below $50 and is free starting at $50. Express always costs $12.

Run `python3 -m unittest -v` with Python 3. The five tests cover the threshold and express pricing. Compare the first patch with the CI repair to see why a passing boundary test alone is insufficient. The failing baseline is intentional.
