from .engine import is_anomaly, measurements


class SimulationRemediation:
    def __init__(self, driver):
        self.driver = driver

    def propose(self, rule, application):
        return f"Remove the {rule} fault from {application} simulation."

    def test(self, rule, application):
        probe = type(self.driver)(lambda *_: 0, self.driver.config)
        probe.inject(rule, application, 60)
        faulty = [probe.generate(focus=application)[0].model_dump() for _ in range(64)]
        probe.faults.clear()
        control = [probe.generate(focus=application)[0].model_dump() for _ in range(64)]
        baseline = measurements(control)[rule]
        observed = measurements(faulty)[rule]
        if not is_anomaly(rule, observed, baseline):
            raise ValueError("Isolated replay did not demonstrate the expected fault")
        return dict(method="isolated simulation replay", samples=128, observed=observed, control=baseline)

    def apply(self, rule, application):
        self.driver.faults.pop((application, rule), None)
