from app.services.ai import AIService


def test_fallback_extracts_truck_and_issue():
    service = AIService()
    service.enabled = False
    parsed = service._fallback('Truck 205 connection red, later check')
    assert parsed['truck_number'] == '205'
    assert parsed['issue_type'] == 'ELD Connection'
    assert parsed['priority'] == 'medium'
