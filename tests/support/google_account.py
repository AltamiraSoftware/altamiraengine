"""A small Google Ads account with memory: what is created can be read back. Synthetic.

It keeps the field names of the v26 reference and answers only the queries the product makes.
"""
import copy
import re

CUSTOMER = '1111111111'
BASE = 'customers/' + CUSTOMER


class Account:
    def __init__(self):
        self.goals = [('PAGE_VIEW', 'WEBSITE', True), ('SUBMIT_LEAD_FORM', 'WEBSITE', True)]
        self.actions = [('900', 'Solicitud', 'SUBMIT_LEAD_FORM'), ('901', 'Visita', 'PAGE_VIEW')]
        self.campaigns, self.fail = {}, {}

    def create(self, ops, ident='77'):
        made = {'groups': {}, 'keywords': [], 'ads': [], 'criteria': [], 'goals': {}}
        for op in ops:
            kind, body = next(iter(op.items()))
            row = copy.deepcopy(body.get('create') or body.get('update'))
            if kind == 'campaignBudgetOperation':
                made['budget'] = {'amountMicros': row['amountMicros'], 'explicitlyShared': row['explicitlyShared']}
            elif kind == 'campaignOperation':
                made['campaign'] = {**row, 'id': ident, 'resourceName': BASE + '/campaigns/' + ident, 'biddingStrategyType': 'MANUAL_CPC', 'primaryStatus': 'PAUSED', 'primaryStatusReasons': ['CAMPAIGN_PAUSED']}
            elif kind == 'adGroupOperation':
                made['groups'][row['resourceName']] = {**row, 'id': str(100 + len(made['groups']))}
            elif kind == 'adGroupCriterionOperation':
                made['keywords'].append({**row, 'approvalStatus': 'APPROVED'})
            elif kind == 'adGroupAdOperation':
                row['ad']['id'] = str(500 + len(made['ads']))
                made['ads'].append({**row, 'policySummary': {'approvalStatus': 'APPROVED', 'reviewStatus': 'REVIEWED'}})
            elif kind == 'campaignCriterionOperation':
                made['criteria'].append({**row, 'type': 'KEYWORD' if 'keyword' in row else 'LOCATION'})
            elif kind == 'campaignConversionGoalOperation':
                _, category, origin = row['resourceName'].rsplit('/', 1)[-1].split('~')
                made['goals'][category, origin] = row['biddable']
        self.campaigns[ident] = made
        return {'mutateOperationResponses': [{'campaignResult': {'resourceName': BASE + '/campaigns/' + ident}}]}

    def query(self, gaql):
        source = re.search(r' FROM (\w+)', gaql)[1]
        if source in self.fail:
            return self.fail[source]
        if source == 'customer_conversion_goal':
            return [{'customerConversionGoal': {'category': a, 'origin': b, 'biddable': on}} for a, b, on in self.goals]
        if source == 'conversion_action':
            return [{'conversionAction': {'id': i, 'resourceName': BASE + '/conversionActions/' + i, 'name': name, 'status': 'ENABLED', 'primaryForGoal': True, 'category': category, 'origin': 'WEBSITE', 'type': 'WEBPAGE'}} for i, name, category in self.actions]
        only = re.search(r"campaign\.id = (\d+)|/campaigns/(\d+)'", gaql)
        out = []
        for ident, made in self.campaigns.items():
            if only and ident not in only.groups():
                continue
            head = {'campaign': made['campaign']}
            if source == 'campaign':
                out.append({**head, 'campaignBudget': made['budget']})
            elif source == 'ad_group':
                out += [{**head, 'adGroup': g} for g in made['groups'].values()]
            elif source == 'ad_group_criterion':
                out += [{**head, 'adGroup': made['groups'][k['adGroup']], 'adGroupCriterion': k} for k in made['keywords']]
            elif source == 'ad_group_ad':
                out += [{**head, 'adGroup': made['groups'][a['adGroup']], 'adGroupAd': a} for a in made['ads']]
            elif source == 'campaign_criterion':
                out += [{**head, 'campaignCriterion': x} for x in made['criteria']]
            elif source == 'conversion_goal_campaign_config':
                out.append({'conversionGoalCampaignConfig': {'campaign': made['campaign']['resourceName'], 'goalConfigLevel': 'CAMPAIGN' if made['goals'] else 'CUSTOMER'}})
            elif source == 'campaign_conversion_goal':
                # Without its own value a goal follows the account default.
                out += [{'campaignConversionGoal': {'campaign': made['campaign']['resourceName'], 'category': a, 'origin': b, 'biddable': made['goals'].get((a, b), on)}} for a, b, on in self.goals]
        return copy.deepcopy(out)
