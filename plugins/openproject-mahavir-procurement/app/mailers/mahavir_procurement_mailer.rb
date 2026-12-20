# frozen_string_literal: true

require "bigdecimal"

class MahavirProcurementMailer < ActionMailer::Base
  default from: -> { Setting.mail_from }
  helper_method :npr_amount

  # Formats with Indian/Nepali (lakh/crore) grouping: 18420000.5 -> "1,84,20,000.50".
  def self.npr_amount(value)
    number = BigDecimal(value.to_s.presence || "0").round(2)
    integer, fraction = format("%.2f", number.abs).split(".")
    if integer.length > 3
      head = integer[0...-3].reverse.scan(/\d{1,2}/).join(",").reverse
      integer = "#{head},#{integer[-3..]}"
    end
    "#{'-' if number.negative?}#{integer}.#{fraction}"
  end

  def npr_amount(value)
    self.class.npr_amount(value)
  end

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
