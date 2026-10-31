"""Conditional transmission channels, not claimed causes or trade signals."""
def india_channels(title, description=''):
    text = (title + ' ' + description).lower()
    rules = [
        (('oil', 'brent', 'opec', 'shipping', 'middle east'), 'Energy / transport',
         'Oil and freight changes may affect India’s import bill, inflation, airlines and energy margins.'),
        (('fed', 'treasury', 'yield', 'dollar', 'interest rate', 'ecb'), 'Rates / currency / capital flows',
         'Global rates and the dollar may affect the rupee, foreign flows and valuation pressure.'),
        (('china', 'pmi', 'copper', 'steel'), 'Metals / global demand',
         'Changes in global demand may affect Indian metal producers and commodity input costs.'),
        (('tariff', 'trade', 'semiconductor', 'technology', 'nasdaq'), 'Exports / technology',
         'Trade and technology developments may affect Indian exporters and IT demand.'),
        (('inflation', 'cpi', 'rbi', 'monetary'), 'Inflation / monetary policy',
         'Inflation developments may change rate expectations and interest-sensitive sector conditions.'),
    ]
    return [{'channel': channel, 'interpretation': explanation,
             'evidence_type': 'POSSIBLE_TRANSMISSION_NOT_PROVEN_CAUSATION'}
            for words, channel, explanation in rules if any(word in text for word in words)]
