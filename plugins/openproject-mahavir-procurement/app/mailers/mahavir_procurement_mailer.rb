# frozen_string_literal: true

class MahavirProcurementMailer < ActionMailer::Base
  default from: -> { Setting.mail_from }

  def workflow_notification(recipient:, snapshot:, action:, request_url:)
    @snapshot = snapshot.with_indifferent_access
    @action = action
    @request_url = request_url
    @instruction = instruction_for(action)

    mail(
      to: recipient,
      subject: subject_for(action)
    )
  end

  private

  def subject_for(action)
    prefix = case action
             when "submit" then "Review needed"
             when "request_changes" then "Revision needed"
             when "review" then "Approval needed"
             when "reject" then "Procurement request rejected"
             when "send" then "Approved procurement request"
             end

    "[Mahavir Shree International] #{prefix}: #{@snapshot[:work_package_subject]}"
  end

  def instruction_for(action)
    case action
    when "submit"
      "Please review this procurement request."
    when "request_changes"
      "Please revise the procurement request and resubmit it."
    when "review"
      "Please complete the final approval for this procurement request."
    when "reject"
      "This procurement request was rejected. Review its history for the reason."
    when "send"
      "This procurement request has completed its approval workflow."
    end
  end
end
